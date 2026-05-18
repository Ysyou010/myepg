import os
import subprocess
import json
import re
import shutil
from datetime import datetime
import requests
import xml.etree.ElementTree as ET

# from copy import deepcopy
# from pathlib import Path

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
# priority 리스트는 DB에서 동적으로 가져오도록 수정되어 삭제되었습니다.

        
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
        # logger.info(self.lines)
        # logger.info(len(self.lines))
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
            # logger.debug(id+"||"+name+"||"+logo+"||"+group+"||"+chno+"||"+chnum+"||"+title)
            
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
        # logger.info(f'get_m3u_channels() : {response.status_code} / {response.reason}')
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
        # logger.error(line[:].strip()) 
        if re.search(pattern, line) == None:
            logger.error(line[:].strip())                 
        else:           
            logger.info(line[29:].strip())        
    except Exception as e:
        logger.exception(f"Exception: {str(e)}")


class MYEPG:

    @classmethod
    def get_priority(cls):
        # DB에 저장된 사용자의 우선순위 값을 가져옵니다.
        priority_str = ModelSetting.get('custom_priority')
        if priority_str:
            # 쉼표(,) 기준으로 나누고 공백을 제거하여 대문자 리스트로 만듭니다.
            current_priority = [p.strip().upper() for p in priority_str.split(',') if p.strip()]
        else:
            current_priority = ['WAVVE', 'TVING', 'SPOTV', 'KT', 'LG', 'SK', 'DAUM', 'NAVER']
        
        # WAVVE 차단 옵션이 켜져 있으면 리스트에서 WAVVE를 뺍니다.
        if ModelSetting.get_bool('block_wavve') and 'WAVVE' in current_priority:
            current_priority.remove('WAVVE')
            
        return current_priority

    @classmethod
    def apply_custom_logos(cls, xml_path):
        """생성된 xmltv 파일에 커스텀 로고를 덮어씌웁니다."""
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
                        
                        # URL이 있으면 URL을 최우선으로, 없으면 로컬 파일 경로를 사용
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

            # delete_directory(file_folder_path)
            make_directory(file_folder_path)
            cls.check_epg2xml(epg2xml_json_path)  

            # --- 에러 해결: FETCH_LIMIT를 각 제공자 블록 내부에 올바르게 삽입 ---
            epg2xml_json = load_json(epg2xml_json_path)
            if epg2xml_json:
                # 1. 이전 단계에서 잘못 삽입되어 에러를 유발하는 최상단 찌꺼기 삭제
                if 'FETCH_LIMIT' in epg2xml_json:
                    del epg2xml_json['FETCH_LIMIT']
                
                # 2. 사용자 설정값을 가져와서 모든 제공자(KT, WAVVE 등) 설정 안에 각각 꽂아줌
                fetch_limit = ModelSetting.get('epg_fetch_limit')
                if fetch_limit and fetch_limit.isdigit():
                    limit_val = int(fetch_limit)
                    for provider_key in epg2xml_json.keys():
                        if isinstance(epg2xml_json[provider_key], dict):
                            epg2xml_json[provider_key]['FETCH_LIMIT'] = limit_val
                            
                save_json(epg2xml_json_path, epg2xml_json)
            # ----------------------------------------------------------------------

            cls.set_wavve_providers(epg2xml_json_path)
            cls.update_channels(epg2xml_json_path, channel_json_path)
            
            if cls.check_channels(channel_json_path):
                cls.set_my_channels(epg2xml_json_path, channel_json_path)
                delete_file(xmltv_xml_path)
                cls.make_xmltv(epg2xml_json_path, channel_json_path, xmltv_xml_path)                
                # --- 커스텀 로고 덮어씌우기 ---
                cls.apply_custom_logos(xmltv_xml_path)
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
                # 기존 방식 
                for provider in providers:
                    # logger.info(f'{provider} : {ModelSetting.get_bool(provider)}')
                    if ModelSetting.get_bool(provider):
                        epg2xml_json[provider]['MY_CHANNELS'] = channel_json[provider]['CHANNELS']
                    else:
                        epg2xml_json[provider]['MY_CHANNELS'] =[]
            else:
                # 2024-01-30 alive m3u 채널명으로 추가
                for provider in providers:
                    epg2xml_json[provider]['MY_CHANNELS'] = []
                    # logger.info(f'reset_my_channels() : {provider}')
                    
                url = ModelSetting.get('alive_m3uall_url').strip()
                # logger.info(url)
                m3u_channels = []
                m3u_channels = get_m3u_channels(url)

                # 중복제거  
                # (ex: MBN, TV CHOSUN, 채널A, 연합뉴스TV, YTN, SBS Biz, SBS M, MBN 플러스, LIFETIME, ANIBOX ...)
                m3u_channels = list(dict.fromkeys(m3u_channels))   
                # logger.info(m3u_channels)

                # 동적으로 설정된 우선순위를 가져와서 매칭 진행
                current_priority = cls.get_priority()
                for p in current_priority:
                    # 안전장치: 혹시 입력한 이름이 channel_json에 없으면 건너뛰기
                    if p not in channel_json: continue 
                    
                    for channel in channel_json[p]['CHANNELS']:
                        for channel_name in m3u_channels:
                            if channel['Name'] == channel_name:
                                # logger.info(f"priority: {p} : {channel_name}")
                                epg2xml_json[p]['MY_CHANNELS'].append(channel)
                                m3u_channels.remove(channel_name)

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
                # 안전장치
                if p not in channel_list: continue 
                
                for channel in channel_list[p]['CHANNELS']:
                    if channel['Name'] == value:        # EBS2, KBS1, KBS2
                        channel['Id'] = key             # EBS 2, 1TV, 2TV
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


    @classmethod
    def make_xmltv(cls, epg2xml_path, channel_path, xml_path):
        logger.info('make_xmltv() start')

        # --limit 옵션을 제거하고 다시 정상적인 명령어로 되돌립니다.
        command = ['epg2xml', 'run', '--config', epg2xml_path, '--channelfile', channel_path, '--xmlfile', xml_path, '--parallel']
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as proc:
            for line in proc.stderr:
                print_log(line)

            ModelSetting.set('epg_updated_time', datetime.now().strftime('%Y-%m-%d %H:%M:%S'))

        logger.info('make_xmltv() end')
