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

# --- 타 플러그인에서 학습한 로고 검증 상속 ---
CUSTOM_LOGO_MAX_BYTES = 5 * 1024 * 1024  # 5MB 용량 제한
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
        }

    def process_menu(self, sub, req):
        arg = ModelSetting.to_dict()
        arg['package_name'] = package_name
        arg['api_epgall'] = ToolUtil.make_apikey_url(f"/{package_name}/api/epgall")
        
        # xmltv.xml 파일 크기 계산
        xmltv_path = os.path.join(os.path.dirname(__file__), 'file', 'xmltv.xml')
        if os.path.exists(xmltv_path):
            size_bytes = os.path.getsize(xmltv_path)
            arg['epg_file_size'] = f"{size_bytes / (1024 * 1024):.2f} MB"
        else:
            arg['epg_file_size'] = "파일 없음"

        # 로고가 저장되는 폴더 경로
        logo_dir = os.path.join(os.path.dirname(__file__), 'file', 'logos')
        arg['custom_logo_asset_dir'] = logo_dir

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
                # 1. 폼 데이터 꺼내기
                source_name = req.form.get('source_channel_name', '').strip()
                standard_name = req.form.get('standard_name', '').strip()
                aka_name = req.form.get('aka_name', '').strip()
                logo_file = req.files.get('logo_file')

                if not source_name or not logo_file:
                    return jsonify({'ret': 'error', 'msg': '원본 채널명과 로고 파일은 필수입니다.'})

                # 2. 확장자 검증 로직 추가 (학습한 내용)
                ext = os.path.splitext(logo_file.filename)[1].lower()
                if ext not in CUSTOM_LOGO_ALLOWED_EXTS:
                    return jsonify({'ret': 'error', 'msg': '지원하지 않는 이미지 확장자입니다.'})

                # 3. 용량 제한 검증 (학습한 내용)
                file_data = logo_file.read()
                if not file_data:
                    return jsonify({'ret': 'error', 'msg': '업로드한 파일이 비어 있습니다.'})
                if len(file_data) > CUSTOM_LOGO_MAX_BYTES:
                    return jsonify({'ret': 'error', 'msg': '로고 파일은 5MB 이하만 업로드할 수 있습니다.'})

                # 4. 저장 폴더 확인 및 파일명 안전 처리
                logo_dir = os.path.join(os.path.dirname(__file__), 'file', 'logos')
                os.makedirs(logo_dir, exist_ok=True)
                
                # 채널명 기반으로 파일명 생성 (특수문자 제외)
                safe_name = "".join([c for c in source_name if c.isalnum() or c in [' ', '_']]).replace(" ", "_")
                filename = f"{safe_name}{ext}"
                filepath = os.path.join(logo_dir, filename)

                # 파일 실제 저장
                with open(filepath, 'wb') as f:
                    f.write(file_data)

                # 5. DB 대신 JSON 파일로 메타데이터 기록 (플러그인 구조 맞춤형)
                logo_db_path = os.path.join(os.path.dirname(__file__), 'file', 'custom_logos.json')
                db_data = {}
                if os.path.exists(logo_db_path):
                    try:
                        with open(logo_db_path, 'r', encoding='utf-8') as f:
                            db_data = json.load(f)
                    except:
                        pass
                
                # 채널명을 키값으로 정보 저장
                db_data[source_name] = {
                    'standard_name': standard_name,
                    'aka_name': aka_name,
                    'filename': filename,
                    'updated_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S')
                }
                
                with open(logo_db_path, 'w', encoding='utf-8') as f:
                    json.dump(db_data, f, ensure_ascii=False, indent=2)

                # 성공 반환
                return jsonify({
                    'ret': 'success',
                    'msg': '로고 파일 저장 및 기록 완료',
                    'stored_filename': filename,
                    'standard_name': standard_name
                })
                
        except Exception as e:
            logger.error(f'Exception:{str(e)}')
            logger.error(traceback.format_exc())
            return jsonify({'ret': 'error', 'msg': str(e)})

    def process_api(self, sub, req):
        try:
            if sub == 'epgall':
                xmltv_path = os.path.join(os.path.dirname(__file__), 'file', 'xmltv.xml')
                return send_file(xmltv_path, mimetype='application/xml')
            
            # --- 추가: 업로드된 로고 이미지를 외부(EPG 등)로 서비스하는 API 라우터 ---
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
