import os
import subprocess
import json
import re
import shutil
from datetime import datetime
import requests
import xml.etree.ElementTree as ET

import yaml
try:
    from yaml import CLoader as Loader
except ImportError:
    from yaml import Loader

from tool import ToolUtil
from framework.init_main import Framework
FRAMEWORK = Framework.get_instance()
SystemModelSetting = FRAMEWORK.SystemModelSetting

from .setup import P

ModelSetting = P.ModelSetting
logger = P.logger


urls = []
providers = ['KT', 'LG', 'SK', 'DAUM', 'NAVER', 'WAVVE', 'TVING', 'SPOTV']
        
class M3uParser:
    def __init__(self, text):
        self.text = text
        self.tracks = []

    def readM3u(self):
        self.readAllLines()
        self.parseFile()
        return self.tracks

    def readAllLines(self):
        self.lines = self.text.splitlines()
        return len(self.lines)

    def parseFile(self):
        numLine = len(self.lines)
        for n in range(numLine):
            line = self.lines[n]
            if line[0] == "#":
                self.manageLine(n)

    def manageLine(self, n):
        lineInfo = self.lines[n]
        lineLink = self.lines[n+1]
        if lineInfo != "#EXTM3U":
            m = re.search("tvg-id=\"(.*?)\"", lineInfo)
            id = m.group(1)
            m = re.search("tvg-name=\"(.*?)\"", lineInfo)
            name = m.group(1)
            m = re.search("tvg-logo=\"(.*?)\"", lineInfo)
            logo = m.group(1)
            m = re.search("group-title=\"(.*?)\"", lineInfo)
            group = m.group(1)
            m = re.search("tvg-chno=\"(.*?)\"", lineInfo)
            chno = m.group(1)
            m = re.search("tvh-chnum=\"(.*?)\"", lineInfo)
            chnum = m.group(1)
            m = re.search("[,](?!.*[,])(.*?)$", lineInfo)
            title = m.group(1)
            
            track = {
                "title": title,
                "tvg-name": name,
                "tvg-ID": id,
                "tvg-logo": logo,
                "tvg-group": group,
                "tvg-chno": chno,
                "tvg-chnum": chnum,
                "titleFile": os.path.basename(lineLink),
                "link": lineLink
            }
            self.tracks.append(track)


def get_m3u_channels(m3u_url) -> list:
    channel_names = []
    try:
        response = requests.get(m3u_url, timeout=30)
        response.raise_for_status()
        channel_names += [track['tvg-name'] for track in M3uParser(response.text).readM3u()]
        return channel_names
    except requests.exceptions.HTTPError:
        raise
    except Exception:
        logger.exception(f'm3u 로부터 채널 이름을 가져오는 중 예외: {m3u_url}')
        

def make_directory(path):
    try:
        if not os.path.exists(path):
            os.makedirs(path)
    except OSError:
        logger.exception(f"Error: Failed to make the {path}.")


def delete_directory(path):
    try:
        if os.path.exists(path):
            shutil.rmtree(path)
            ModelSetting.set('epg_updated_time', '')
            logger.info(f"설정 폴더 삭제 : {path}")
        else:
            logger.info(f"폴더가 없습니다 : {path}")
    except OSError:
        logger.exception(f"Error: Failed to delete the {path}.")


def delete_file(path):
    try:
        if os.path.exists(path):
            os.remove(path)
            P.logger.info(f"파일 삭제 : {path}")
    except OSError:
        logger.exception(f"Error: Failed to delete the {path}.")


def load_json(path):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception as e: 
        logger.exception(f'Exception:{str(e)}')


def save_json(path, json_data):
    try:
        with open(path, 'w', encoding='utf-8') as f:
            txt = json.dumps(json_data, ensure_ascii=False, indent=2)
            txt = re.sub(r",\n\s{8}\"", ', "', txt)
            txt = re.sub(r"\s{6}{\s+(.*)\s+}", r"      { \g<1> }", txt)
            f.write(txt)
    except Exception as e: 
        logger.exception(f'Exception:{str(e)}')


def load_yaml(file):
    try:
        return yaml.load(file, Loader=Loader)
    except TypeError:
        with open(file, "r", encoding='utf-8') as fp:
            return yaml.load(fp, Loader=Loader)


def get_wavve_proxy() -> str:  
    try:      
        support_site = FRAMEWORK.PluginManager.get_plugin_instance('support_site')
        use_proxy = support_site.ModelSetting.get_bool('site_wavve_use_proxy')
        proxy_url = support_site.ModelSetting.get('site_wavve_proxy_url')
        return use_proxy and proxy_url or ""    
    except Exception as e:
        logger.exception(f"get_wavve_proxy : {str(e)}")


def print_log(line):
    pattern = "([0-9]+)/*([0-9]+)/*([0-9]+)\s*([0-9]+):*([0-9]+):*([0-9]+)\s"
    try:
        if re.search(pattern, line) == None:
            logger.error(line[:].strip())                 
        else:           
            logger.info(line[29:].strip())        
    except Exception as e:
        logger.exception(f"Exception: {str(e)}")


class MYEPG:

    @classmethod
    def get_priority(cls):
        priority_str = ModelSetting.get('custom_priority')
        if priority_str:
            current_priority = [p.strip().upper() for p in priority_str.split(',') if p.strip()]
        else:
            current_priority = ['WAVVE', 'TVING', 'SPOTV', 'KT', 'LG', 'SK', 'DAUM', 'NAVER']
        
        if ModelSetting.get_bool('block_wavve') and 'WAVVE' in current_priority:
            current_priority.remove('WAVVE')
            
        return current_priority

    @classmethod
    def apply_custom_logos(cls, xml_path):
        """생성된 xmltv 파일에 커스텀 로고(또는 외부 URL)를 덮어씌웁니다."""
        try:
            logger.info('apply_custom_logos() start')
            logo_db_path = os.path.join(os.path.dirname(__file__), 'file', 'custom_logos.json')
            
            if not os.path.exists(logo_db_path) or not os.path.exists(xml_path):
                return
            
            custom_logos = load_json(logo_db_path)
            if not custom_logos:
                return

            tree = ET.parse(xml_path)
            root = tree.getroot()
            changed = False
            
            for channel in root.findall('channel'):
                display_names = [dn.text for dn in channel.findall('display-name') if dn.text]
                for cname in display_names:
                    if cname in custom_logos:
                        logo_url = custom_logos[cname].get('logo_url')
                        filename = custom_logos[cname].get('filename')
                        final_url = ''
                        
                        # URL이 입력되었으면 우선 적용, 아니면 업로드된 파일 적용
                        if logo_url:
                            final_url = logo_url
                        elif filename:
                            final_url = ToolUtil.make_apikey_url(f"/{P.package_name}/api/logo?filename={filename}")
                            
                        if final_url:
                            icon = channel.find('icon')
                            if icon is None:
                                icon = ET.SubElement(channel, 'icon')
                            
                            icon.set('src', final_url)
                            changed = True
                            break
            
            if changed:
                tree.write(xml_path, encoding='UTF-8', xml_declaration=True)
                logger.info('apply_custom_logos() successfully updated custom logos.')
            
            logger.info('apply_custom_logos() end')
        except Exception as e:
            logger.exception(f'Exception in apply_custom_logos: {str(e)}')

    @classmethod
    def epg_update_script(cls):
        try:
            logger.info('epg_update_script start()')
            
            plugin_path = os.path.dirname(__file__)
            file_folder_path = os.path.join(plugin_path, 'file')
            epg2xml_json_path = os.path.join(file_folder_path, 'epg2xml.json')
            channel_json_path = os.path.join(file_folder_path, 'Channel.json') 
            xmltv_xml_path = os.path.join(file_folder_path, 'xmltv.xml')

            make_directory(file_folder_path)
            cls.check_epg2xml(epg2xml_json_path)  

            epg2xml_json = load_json(epg2xml_json_path)
            if epg2xml_json:
                if 'FETCH_LIMIT' in epg2xml_json:
                    del epg2xml_json['FETCH_LIMIT']
                
                fetch_limit = ModelSetting.get('epg_fetch_limit')
                if fetch_limit and fetch_limit.isdigit():
                    limit_val = int(fetch_limit)
                    for provider_key in epg2xml_json.keys():
                        if isinstance(epg2xml_json[provider_key], dict):
                            epg2xml_json[provider_key]['FETCH_LIMIT'] = limit_val
                            
                save_json(epg2xml_json_path, epg2xml_json)

            cls.set_wavve_providers(epg2xml_json_path)
            cls.update_channels(epg2xml_json_path, channel_json_path)
            
            if cls.check_channels(channel_json_path):
                cls.set_my_channels(epg2xml_json_path, channel_json_path)
                # 임시 파일에 먼저 만들고, 정상일 때만 기존 xmltv.xml을 교체한다.
                # (제공처 하나가 실패해 결과가 비면 이전 EPG를 그대로 유지)
                tmp_xml_path = xmltv_xml_path + '.tmp'
                delete_file(tmp_xml_path)
                cls.make_xmltv(epg2xml_json_path, channel_json_path, tmp_xml_path)
                ok, reason = cls.validate_xmltv(tmp_xml_path)
                if ok:
                    cls.apply_custom_logos(tmp_xml_path)
                    cls.merge_samsung_tvplus(tmp_xml_path)
                    os.replace(tmp_xml_path, xmltv_xml_path)
                    ModelSetting.set('epg_updated_time', datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
                    logger.info(f'xmltv.xml updated: {reason}')
                else:
                    delete_file(tmp_xml_path)
                    logger.error(f'새 EPG가 비정상이라 기존 xmltv.xml을 유지합니다: {reason}')
            else:
                logger.error('No channel.json file')

            logger.info('epg_update_script() end')
        except requests.exceptions.HTTPError:
            raise          
        except Exception as e: 
            logger.exception(f'Exception:{str(e)}')


    @classmethod
    def set_wavve_providers(cls, epg2xml_path):
        try:
            logger.info('set_wavve_providers() start')
            epg2xml_json = load_json(epg2xml_path)

            if 'WAVVE' in epg2xml_json.keys():
                if ModelSetting.get_bool('block_wavve'):
                    epg2xml_json['WAVVE']['ENABLED'] = False
                    epg2xml_json['WAVVE']['HTTP_PROXY'] = None
                    epg2xml_json['WAVVE']['MY_CHANNELS'] = []
                    if 'WAVVE' in providers: providers.remove('WAVVE')
                else:
                    epg2xml_json['WAVVE']['ENABLED'] =  True                            
                    epg2xml_json['WAVVE']['HTTP_PROXY'] = proxy if (proxy := get_wavve_proxy()) != '' else None
                    epg2xml_json['WAVVE']['MY_CHANNELS'] = []
                    if 'WAVVE' not in providers: providers.insert(5, 'WAVVE')

            save_json(epg2xml_path, epg2xml_json)

            logger.info('set_wavve_providers() end')
        except Exception as e: 
            logger.exception(f'Exception:{str(e)}')


    @classmethod
    def set_my_channels(cls, epg2xml_path, channel_path):
        try:
            logger.info('set_my_channels() start')
            epg2xml_json = load_json(epg2xml_path)
            channel_json = load_json(channel_path)

            if not ModelSetting.get_bool('use_alive_m3u'):
                for provider in providers:
                    if ModelSetting.get_bool(provider):
                        epg2xml_json[provider]['MY_CHANNELS'] = channel_json[provider]['CHANNELS']
                    else:
                        epg2xml_json[provider]['MY_CHANNELS'] =[]
            else:
                # 우선순위에 KBS/MBC/SBS 등을 넣어도 실행마다 중복으로 쌓이지 않도록 모든 제공자 초기화
                for provider, section in epg2xml_json.items():
                    if isinstance(section, dict) and 'MY_CHANNELS' in section:
                        section['MY_CHANNELS'] = []
                    
                url = ModelSetting.get('alive_m3uall_url').strip()
                m3u_channels = []
                m3u_channels = get_m3u_channels(url)

                m3u_channels = list(dict.fromkeys(m3u_channels))   

                current_priority = cls.get_priority()

                def norm(name):
                    # 대소문자·공백 차이 무시 (예: 'SPOTV Prime' == 'SPOTV PRIME')
                    return re.sub(r'\s+', '', str(name or '')).lower()

                # 1차: 이름이 정확히 같은 채널, 2차: 대소문자·공백만 다른 채널
                for loose in (False, True):
                    for p in current_priority:
                        if p not in channel_json: continue
                        for channel in channel_json[p]['CHANNELS']:
                            key = norm(channel['Name']) if loose else channel['Name']
                            matched = next((n for n in m3u_channels if (norm(n) if loose else n) == key), None)
                            if matched is None:
                                continue
                            if loose and matched != channel['Name']:
                                # EPG display-name이 m3u 채널명과 같아야 앱이 연결하므로 m3u 이름을 사용
                                channel = dict(channel, Name=matched)
                                logger.info(f'채널명 대소문자/공백 보정 매칭: {matched} -> [{p}] {channel["ServiceId"]}')
                            epg2xml_json[p]['MY_CHANNELS'].append(channel)
                            m3u_channels.remove(matched)

                # 3차: 설정의 'EPG 채널명 매핑' (m3u 채널명 = EPG 채널명)
                name_map = {}
                for line in str(ModelSetting.get('channel_name_map') or '').splitlines():
                    line = line.strip()
                    if not line or line.startswith('#') or '=' not in line:
                        continue
                    src, dst = [x.strip() for x in line.split('=', 1)]
                    if src and dst:
                        name_map[norm(src)] = dst
                for m3u_name in list(m3u_channels):
                    target = name_map.get(norm(m3u_name))
                    if not target:
                        continue
                    found = None
                    for p in current_priority:
                        if p not in channel_json: continue
                        found = next((c for c in channel_json[p]['CHANNELS'] if norm(c['Name']) == norm(target)), None)
                        if found:
                            break
                    if found:
                        epg2xml_json[p]['MY_CHANNELS'].append(dict(found, Name=m3u_name))
                        m3u_channels.remove(m3u_name)
                        logger.info(f'채널명 매핑: {m3u_name} -> [{p}] {found["Name"]} ({found["ServiceId"]})')
                    else:
                        logger.warning(f'채널명 매핑 대상을 찾지 못함: {m3u_name} -> {target}')

                # 로고가 없는 채널(NAVER 등)은 다른 제공자의 같은 이름 채널 로고를 사용
                icon_index = {}
                for p in list(current_priority) + [k for k in channel_json if k not in current_priority]:
                    for c in (channel_json.get(p) or {}).get('CHANNELS', []):
                        if c.get('Icon_url'):
                            icon_index.setdefault(norm(c['Name']), c['Icon_url'])
                filled = 0
                for p, section in epg2xml_json.items():
                    my = (section.get('MY_CHANNELS') if isinstance(section, dict) else None) or []
                    for i, c in enumerate(my):
                        if not c.get('Icon_url'):
                            icon = icon_index.get(norm(c.get('Name')))
                            if icon:
                                my[i] = dict(c, Icon_url=icon)
                                filled += 1
                if filled:
                    logger.info(f'다른 제공자 로고로 채운 채널 수 : {filled}')

                logger.info(f'EPG 정보 없는 채널 : {m3u_channels}')


            save_json(epg2xml_path, epg2xml_json)
            
            logger.info('set_my_channels() end')
        except requests.exceptions.HTTPError:
            raise            
        except Exception as e: 
            logger.exception(f'Exception:{str(e)}')


    @classmethod
    def add_ids_to_missing_channel(cls, key, value, epg2xml_list, channel_list):
        try: 
            current_priority = cls.get_priority()
            for p in current_priority:
                if p not in channel_list: continue 
                
                for channel in channel_list[p]['CHANNELS']:
                    if channel['Name'] == value:        
                        channel['Id'] = key             
                        logger.info(channel)
                        epg2xml_list[p]['MY_CHANNELS'].append(channel)
                        return 
        except Exception as e: 
            logger.exception(f'Exception: {str(e)}')


    @classmethod
    def check_epg2xml(cls, epg2xml_path):
        try: 
            if not os.path.exists(epg2xml_path):  
                logger.info(f'checkEpg2xml {epg2xml_path} 생성')
                cls.make_epg2xml(epg2xml_path)
        except Exception as e: 
            logger.exception(f'Exception: {str(e)}')


    @classmethod
    def check_channels(cls, channel_path):
        try:
            if os.path.exists(channel_path):
                return True
            else:
                return False
        except Exception as e:
            logger.exception(f"Exception: {str(e)}")
        

    @classmethod
    def make_epg2xml(cls, epg2xml_path):
        logger.info("make_epg2xml() start")

        command = ['epg2xml', 'run', '--config', epg2xml_path, '--parallel']
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as proc:
            for line in proc.stderr:
                print_log(line)

        logger.info('make_epg2xml() end')


    @classmethod
    def update_channels(cls, epg2xml_path, channel_path):
        P.logger.info('update_channels() start')

        command = ['epg2xml', 'update_channels', '--config', epg2xml_path, '--channelfile', channel_path, '--parallel']
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as proc:
            for line in proc.stderr:
                print_log(line)

        P.logger.info('update_channels() end')


    SAMSUNG_TVPLUS_EPG_URL = 'https://i.mjh.nz/SamsungTVPlus/kr.xml.gz'

    @classmethod
    def get_samsung_tvplus_channels(cls):
        """alive.yaml의 fix_url 중 키가 sstv_<채널ID> 인 채널을 {채널ID: 채널명} 으로 돌려준다."""
        path_data = getattr(FRAMEWORK, 'path_data', None) or '/data'
        alive_yaml = os.path.join(path_data, 'db', 'alive.yaml')
        if not os.path.exists(alive_yaml):
            return {}
        with open(alive_yaml, 'r', encoding='utf-8') as fp:
            prefs = yaml.load(fp, Loader=Loader) or {}
        fix_url = (prefs.get('channel_source') or {}).get('fix_url') or {}
        ret = {}
        for key, value in fix_url.items():
            if not str(key).startswith('sstv_') or not isinstance(value, dict):
                continue
            if not value.get('use', True) or not value.get('name'):
                continue
            ret[str(key)[len('sstv_'):]] = value['name']
        return ret

    @classmethod
    def merge_samsung_tvplus(cls, xml_path):
        """삼성 TV 플러스 공개 EPG에서 alive에 등록한 채널만 골라 xmltv에 덧붙인다.
        채널 id와 display-name은 alive 채널명(예: 'YTN (TV+)')으로 바꿔 m3u와 맞춘다.
        실패해도 기존 EPG는 그대로 둔다."""
        try:
            channels = cls.get_samsung_tvplus_channels()
            if not channels:
                return
            logger.info(f'merge_samsung_tvplus() start: {len(channels)} channels')
            import gzip
            res = requests.get(cls.SAMSUNG_TVPLUS_EPG_URL, timeout=60)
            res.raise_for_status()
            data = res.content
            if data[:2] == b'\x1f\x8b':
                data = gzip.decompress(data)
            src = ET.fromstring(data)

            tree = ET.parse(xml_path)
            root = tree.getroot()
            existing = {c.get('id') for c in root.findall('channel')}
            for c in root.findall('channel'):
                existing.update(dn.text for dn in c.findall('display-name') if dn.text)

            added = {}
            new_channels = []
            for c in src.findall('channel'):
                cid = c.get('id')
                name = channels.get(cid)
                if not name or name in existing:
                    continue
                ch = ET.Element('channel', {'id': name})
                ET.SubElement(ch, 'display-name').text = name
                icon = c.find('icon')
                if icon is not None and icon.get('src'):
                    ET.SubElement(ch, 'icon', {'src': icon.get('src')})
                new_channels.append(ch)
                added[cid] = name
            if not added:
                logger.info('merge_samsung_tvplus() nothing to add')
                return

            # channel 요소는 programme 요소보다 앞에 있어야 한다.
            children = list(root)
            pos = next((i for i, e in enumerate(children) if e.tag == 'programme'), len(children))
            for i, ch in enumerate(new_channels):
                root.insert(pos + i, ch)

            programmes = 0
            for p in src.findall('programme'):
                name = added.get(p.get('channel'))
                if not name:
                    continue
                p.set('channel', name)
                p.tail = None
                root.append(p)
                programmes += 1

            ET.indent(tree, space='  ')
            tree.write(xml_path, encoding='UTF-8', xml_declaration=True)
            logger.info(f'merge_samsung_tvplus() end: channels={len(added)} programmes={programmes}')
        except Exception as e:
            logger.exception(f'Exception in merge_samsung_tvplus: {str(e)}')

    @classmethod
    def make_xmltv(cls, epg2xml_path, channel_path, xml_path):
        logger.info('make_xmltv() start')

        command = ['epg2xml', 'run', '--config', epg2xml_path, '--channelfile', channel_path, '--xmlfile', xml_path, '--parallel']
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as proc:
            for line in proc.stderr:
                print_log(line)

        logger.info('make_xmltv() end')


    @classmethod
    def validate_xmltv(cls, xml_path, min_programmes=1):
        """만들어진 xmltv 파일이 XML로 읽히고 프로그램이 들어 있는지 확인한다."""
        try:
            if not os.path.exists(xml_path) or os.path.getsize(xml_path) == 0:
                return False, 'empty file'
            channels = programmes = 0
            for _, elem in ET.iterparse(xml_path, events=('end',)):
                if elem.tag == 'channel':
                    channels += 1
                elif elem.tag == 'programme':
                    programmes += 1
                    elem.clear()
            if programmes < min_programmes:
                return False, f'channels={channels} programmes={programmes}'
            return True, f'channels={channels} programmes={programmes}'
        except Exception as e:
            return False, f'invalid xml: {e}'
