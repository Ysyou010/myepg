from tool import ToolUtil
from flask import send_file, jsonify, render_template, abort, request
from .setup import P
from .myepg_handle import MYEPG, delete_directory
import os, traceback, json
from datetime import datetime
from plugin import F, PluginModuleBase  

logger = P.logger
package_name = P.package_name
ModelSetting = P.ModelSetting
scheduler = F.scheduler

CUSTOM_LOGO_MAX_BYTES = 5 * 1024 * 1024  
CUSTOM_LOGO_ALLOWED_EXTS = ['.png', '.jpg', '.jpeg', '.gif', '.webp', '.svg']

class ModuleMain(PluginModuleBase):

    def __init__(self, P):
        super(ModuleMain, self).__init__(P, name='main', first_menu='setting', scheduler_desc="epg2xml API")
        self.db_default = {
            f'{self.name}_db_version' : '1',
            f'{self.name}_auto_start' : 'False',
            f'{self.name}_interval' : '0 3 * * *',
            'KT': 'False',
            'LG': 'False',
            'SK': 'False',
            'DAUM': 'False',
            'NAVER': 'False',
            'WAVVE': 'False',
            'TVING': 'False',
            'SPOTV': 'False',
            'block_wavve': 'False',
            'use_alive_m3u': 'False',
            'epg_updated_time': '',
            'alive_m3uall_url': ToolUtil.make_apikey_url(f"/alive/api/m3uall"),
            'custom_priority': 'WAVVE, TVING, SPOTV, KT, LG, SK, DAUM, NAVER',
            'epg_fetch_limit': '2',
            'channel_name_map': 'SPOTV Golf&Health = SPOTV Golf+',
        }

    def process_menu(self, sub, req):
        arg = ModelSetting.to_dict()
        arg['package_name'] = package_name
        arg['api_epgall'] = ToolUtil.make_apikey_url(f"/{package_name}/api/epgall")
        
        xmltv_path = os.path.join(os.path.dirname(__file__), 'file', 'xmltv.xml')
        if os.path.exists(xmltv_path):
            size_bytes = os.path.getsize(xmltv_path)
            arg['epg_file_size'] = f"{size_bytes / (1024 * 1024):.2f} MB"
        else:
            arg['epg_file_size'] = "파일 없음"

        logo_dir = os.path.join(os.path.dirname(__file__), 'file', 'logos')
        arg['custom_logo_asset_dir'] = logo_dir

        logo_db_path = os.path.join(os.path.dirname(__file__), 'file', 'custom_logos.json')
        custom_logos = {}
        if os.path.exists(logo_db_path):
            try:
                with open(logo_db_path, 'r', encoding='utf-8') as f:
                    custom_logos = json.load(f)
            except Exception as e:
                logger.error(f'Failed to load custom_logos: {str(e)}')
        arg['custom_logos'] = custom_logos

        if sub == 'setting':
            arg['is_include'] = scheduler.is_include(self.get_scheduler_name())
            arg['is_running'] = scheduler.is_running(self.get_scheduler_name())

        return render_template(f'{package_name}_{self.name}_{sub}.html', arg=arg)
    
    def process_command(self, command, arg1, arg2, arg3, req):
        ret = {'ret':'success'}
        if command == 'delete_setting_file':
            file_folder_path = os.path.join(os.path.dirname(__file__), 'file')
            delete_directory(file_folder_path)
            ret = {f'ret':'success', 'msg':'삭제 명령을 전달하였습니다.'}
        elif command == 'make_epg':
            logger.info('make_epg')
            MYEPG.epg_update_script()
            updated_time = ModelSetting.get('epg_updated_time')
            
            xmltv_path = os.path.join(os.path.dirname(__file__), 'file', 'xmltv.xml')
            file_size = "파일 없음"
            if os.path.exists(xmltv_path):
                size_bytes = os.path.getsize(xmltv_path)
                file_size = f"{size_bytes / (1024 * 1024):.2f} MB"
            
            ret = {'ret':'success', 'updated_time': updated_time, 'file_size': file_size, 'msg':'생성을 시작합니다.'}
        return jsonify(ret)

    def process_ajax(self, sub, req):
        try:
            if sub == 'upload_custom_logo':
                source_name = req.form.get('source_channel_name', '').strip()
                standard_name = req.form.get('standard_name', '').strip()
                original_name = req.form.get('original_name', '').strip()  # 수정 모드일 때 기존 원본 채널명
                logo_file = req.files.get('logo_file')
                logo_url = req.form.get('logo_url', '').strip()

                if not source_name:
                    return jsonify({'ret': 'error', 'msg': '원본 채널명은 필수입니다.'})

                logo_dir = os.path.join(os.path.dirname(__file__), 'file', 'logos')
                logo_db_path = os.path.join(os.path.dirname(__file__), 'file', 'custom_logos.json')
                db_data = {}
                if os.path.exists(logo_db_path):
                    try:
                        with open(logo_db_path, 'r', encoding='utf-8') as f:
                            db_data = json.load(f)
                    except Exception:
                        pass

                existing = {}
                if original_name:
                    if original_name not in db_data:
                        return jsonify({'ret': 'error', 'msg': '수정할 로고를 찾을 수 없습니다. 새로고침 후 다시 시도하세요.'})
                    existing = db_data[original_name]
                    if source_name != original_name and source_name in db_data:
                        return jsonify({'ret': 'error', 'msg': f'[{source_name}] 로고가 이미 있습니다. 다른 원본 채널명을 입력하세요.'})

                old_filename = existing.get('filename')
                if not logo_file and not logo_url and not old_filename:
                    return jsonify({'ret': 'error', 'msg': '로고 파일이나 URL 중 하나는 입력해야 합니다.'})

                filename = None

                # 파일이 업로드된 경우 처리
                if logo_file:
                    ext = os.path.splitext(logo_file.filename)[1].lower()
                    if ext not in CUSTOM_LOGO_ALLOWED_EXTS:
                        return jsonify({'ret': 'error', 'msg': '지원하지 않는 이미지 확장자입니다.'})

                    file_data = logo_file.read()
                    if not file_data:
                        return jsonify({'ret': 'error', 'msg': '업로드한 파일이 비어 있습니다.'})
                    if len(file_data) > CUSTOM_LOGO_MAX_BYTES:
                        return jsonify({'ret': 'error', 'msg': '로고 파일은 5MB 이하만 업로드할 수 있습니다.'})

                    os.makedirs(logo_dir, exist_ok=True)
                    safe_name = "".join([c for c in source_name if c.isalnum() or c in [' ', '_']]).replace(" ", "_")
                    filename = f"{safe_name}{ext}"
                    with open(os.path.join(logo_dir, filename), 'wb') as f:
                        f.write(file_data)
                elif old_filename and not logo_url:
                    # 수정 시 새 파일도 URL도 없으면 기존 파일 유지
                    filename = old_filename

                # 저장할 데이터 조립
                entry_data = {
                    'standard_name': standard_name,
                    'updated_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S')
                }
                if logo_url:
                    entry_data['logo_url'] = logo_url
                if filename:
                    entry_data['filename'] = filename

                if original_name and original_name != source_name:
                    # 이름이 바뀌어도 목록 순서는 그대로 유지
                    db_data = {(source_name if k == original_name else k): (entry_data if k == original_name else v) for k, v in db_data.items()}
                else:
                    db_data[source_name] = entry_data

                with open(logo_db_path, 'w', encoding='utf-8') as f:
                    json.dump(db_data, f, ensure_ascii=False, indent=2)

                # 더 이상 쓰지 않는 기존 로고 파일 정리
                if old_filename and old_filename != filename:
                    still_used = any(v.get('filename') == old_filename for v in db_data.values())
                    old_path = os.path.join(logo_dir, old_filename)
                    if not still_used and os.path.exists(old_path):
                        try:
                            os.remove(old_path)
                        except Exception as e:
                            logger.warning(f"Failed to delete old logo image: {str(e)}")

                return jsonify({'ret': 'success', 'msg': '로고 수정 완료' if original_name else '로고 등록 완료'})

            elif sub == 'delete_custom_logo':
                channel_name = req.form.get('channel_name', '').strip()
                if not channel_name:
                    return jsonify({'ret': 'error', 'msg': '삭제할 채널명이 없습니다.'})
                
                logo_db_path = os.path.join(os.path.dirname(__file__), 'file', 'custom_logos.json')
                db_data = {}
                if os.path.exists(logo_db_path):
                    try:
                        with open(logo_db_path, 'r', encoding='utf-8') as f:
                            db_data = json.load(f)
                    except:
                        pass
                
                if channel_name in db_data:
                    filename = db_data[channel_name].get('filename')
                    if filename:
                        logo_path = os.path.join(os.path.dirname(__file__), 'file', 'logos', filename)
                        if os.path.exists(logo_path):
                            try:
                                os.remove(logo_path)
                            except Exception as e:
                                logger.warning(f"Failed to delete logo image: {str(e)}")
                    
                    del db_data[channel_name]
                    with open(logo_db_path, 'w', encoding='utf-8') as f:
                        json.dump(db_data, f, ensure_ascii=False, indent=2)
                    
                    return jsonify({'ret': 'success', 'msg': '로고가 삭제되었습니다.'})
                return jsonify({'ret': 'error', 'msg': '해당 로고를 찾을 수 없습니다.'})
                
        except Exception as e:
            logger.error(f'Exception:{str(e)}')
            logger.error(traceback.format_exc())
            return jsonify({'ret': 'error', 'msg': str(e)})

    def process_api(self, sub, req):
        try:
            if sub == 'epgall':
                xmltv_path = os.path.join(os.path.dirname(__file__), 'file', 'xmltv.xml')
                return send_file(xmltv_path, mimetype='application/xml')
            
            elif sub == 'logo':
                filename = req.args.get('filename')
                if filename:
                    logo_path = os.path.join(os.path.dirname(__file__), 'file', 'logos', filename)
                    if os.path.exists(logo_path):
                        return send_file(logo_path)
                return abort(404)
                
        except Exception as e: 
            logger.error(f'Exception:{str(e)}')
            logger.error(traceback.format_exc())

    def scheduler_function(self):
        try:
            MYEPG.epg_update_script()            
        except Exception as e:
            logger.error(f'Exception:{str(e)}')
            logger.error(traceback.format_exc())
