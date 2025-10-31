#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
后端API服务 - 道路病害智能服务助手
基于database.py的API实现
"""

from flask import Flask, request, jsonify
from flask_cors import CORS
import os
import uuid
import json
import base64
import hmac
import hashlib
import time
import requests
import traceback
import logging
from datetime import datetime
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from dotenv import load_dotenv

# 加载环境变量
load_dotenv()

# 创建Flask应用
app = Flask(__name__)
CORS(app)  # 允许跨域请求

# 设置日志
log_dir = "logs"
if not os.path.exists(log_dir):
    os.makedirs(log_dir)

log_file = os.path.join(log_dir, f"road_damage_api_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log")
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(log_file, encoding='utf-8'),
        logging.StreamHandler()
    ]
)

# 从环境变量加载配置信息 - 使用与database.py相同的配置
API_BASE_URL = os.getenv("API_BASE_URL", "https://www.das-ai.com")
APP_KEY = os.getenv("APP_KEY", "hengnaowueL9IzCaCTRADXvJZ1Y")
APP_SECRET = os.getenv("APP_SECRET", "frhozvq85j71fgvkxevrbzrfi29jkub1")
USER_APP_KEY = os.getenv("USER_APP_KEY", "hengnaoUK_QHPSL0yBd5DMOAiBXNW9")
AGENT_ID = os.getenv("AGENT_ID", "7a2c7514-20f8-4fd5-8c77-0056e7e81b17")

# 打印当前使用的配置信息
logging.info(f"道路病害服务 - 当前使用的API_BASE_URL: {API_BASE_URL}")
logging.info(f"道路病害服务 - 当前使用的AGENT_ID: {AGENT_ID}")

# 禁用代理设置
os.environ['HTTP_PROXY'] = ''
os.environ['HTTPS_PROXY'] = ''
os.environ['http_proxy'] = ''
os.environ['https_proxy'] = ''

# 设置请求超时时间（秒）
REQUEST_TIMEOUT = 600

# 创建自定义会话以禁用代理并添加重试机制
def create_session():
    session = requests.Session()
    session.trust_env = False  # 不使用环境变量中的代理设置
    session.proxies = {
        'http': None,
        'https': None
    }
    
    # 配置重试策略
    retry_strategy = Retry(
        total=3,  # 最多重试3次
        status_forcelist=[429, 500, 502, 503, 504],  # 这些状态码会触发重试
        allowed_methods=["GET", "POST"],  # 允许GET和POST方法重试
        backoff_factor=1  # 重试间隔
    )
    
    adapter = HTTPAdapter(max_retries=retry_strategy)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    
    return session

# 生成HMACSHA256签名
def generate_signature():
    timestamp = str(int(time.time() * 1000))  # 当前时间戳（毫秒）
    
    # 签名生成公式：timestamp + "\n" + appSecret + "\n" + appKey
    message = f"{timestamp}\n{APP_SECRET}\n{APP_KEY}"
    
    # 计算HMACSHA256签名
    signature = hmac.new(
        APP_SECRET.encode('utf-8'),
        message.encode('utf-8'),
        hashlib.sha256
    ).digest()
    
    # Base64编码签名
    signature_b64 = base64.b64encode(signature).decode('utf-8')
    
    return timestamp, signature_b64

# 生成认证头
def get_auth_headers(content_type="application/json"):
    timestamp, signature = generate_signature()
    
    # 构建认证头
    headers = {
        "appKey": APP_KEY,
        "sign": f"{timestamp}{signature}",
        "Content-Type": content_type,
        "Accept": "application/octet-stream"
    }
    
    return headers

# 调用智能体服务
def call_agent_service(user_input, session_id, additional_params=None):
    """调用道路病害智能体服务"""
    agent_url = f"{API_BASE_URL}/open/api/v2/agent/execute"
    
    # 获取认证头
    headers = get_auth_headers()
    
    # 准备结构化输入参数
    inputs = {
        "file": "",  # 空字符串，表示没有文件
        "input": user_input
    }
    
    # 合并额外参数
    if additional_params:
        inputs.update(additional_params)
    
    # 准备请求体
    payload = {
        "id": AGENT_ID,                   # 智能体ID
        "sid": session_id,                # 会话ID
        "inputs": inputs                  # 结构化输入
    }
    
    try:
        # 显示详细的请求信息
        request_info = f"道路病害服务调用智能体: {agent_url}"
        logging.info(request_info)
        
        # 记录开始时间
        start_time = time.time()
        logging.info(f"道路病害服务开始调用智能体，时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
        
        # 使用无代理会话
        session = create_session()
        response = session.post(
            agent_url, 
            headers=headers, 
            json=payload,
            timeout=REQUEST_TIMEOUT,
            verify=True
        )
        
        # 计算请求耗时
        elapsed_time = time.time() - start_time
        logging.info(f"道路病害服务智能体调用完成，耗时: {elapsed_time:.2f}秒")
        
        response_data = response.json()
        
        # 记录智能体响应到日志文件
        logging.info(f"道路病害服务用户输入: {user_input}")
        logging.info(f"道路病害服务智能体响应: {json.dumps(response_data, ensure_ascii=False, indent=2)}")
        
        if response.status_code == 200 and response_data.get("code") == 0:
            return response_data
        else:
            error_message = f"错误代码: {response_data.get('code')}, 消息: {response_data.get('message', '未知错误')}"
            logging.error(f"道路病害服务调用智能体失败: {error_message}")
            return {"error": error_message}
    except requests.exceptions.Timeout:
        error_msg = f"道路病害服务调用智能体超时 (>{REQUEST_TIMEOUT}秒)。请稍后重试。"
        logging.error(error_msg)
        return {"error": error_msg}
    except Exception as e:
        error_msg = f"道路病害服务调用智能体异常: {str(e)}"
        logging.error(error_msg)
        return {"error": str(e)}

# 从响应中提取文件ID和output内容
def extract_response_data(response):
    """从智能体响应中提取文件ID和output内容"""
    file_id = None
    output_content = None
    
    try:
        # 检查data.results字段中是否有output和merged_file
        if response and response.get("data"):
            if response["data"].get("results"):
                # 提取output
                if response["data"]["results"].get("output"):
                    output_content = response["data"]["results"]["output"]
                    logging.info(f"道路病害服务从results中提取到output内容")
                    
                    # 检查output内容中是否包含merged_file
                    if isinstance(output_content, str) and "merged_file" in output_content:
                        try:
                            # 尝试解析output中的JSON
                            parsed_output = json.loads(output_content)
                            if parsed_output and parsed_output.get("merged_file"):
                                file_id = parsed_output["merged_file"]
                                logging.info(f"道路病害服务从output内容中提取到merged_file: {file_id}")
                        except:
                            # 使用正则表达式提取
                            try:
                                import re
                                match = re.search(r'"merged_file"\s*:\s*"(file:[^"]+)"', output_content)
                                if match:
                                    file_id = match.group(1)
                                    logging.info(f"道路病害服务使用正则从output内容中提取到merged_file: {file_id}")
                            except Exception as e:
                                logging.error(f"道路病害服务从output提取merged_file出错: {str(e)}")
                
                # 提取merged_file
                if response["data"]["results"].get("merged_file"):
                    file_id = response["data"]["results"]["merged_file"]
                    logging.info(f"道路病害服务从results中提取到文件ID: {file_id}")
        
        # 检查session.messages中的内容
        if not output_content and response and response.get("data") and response["data"].get("session") and response["data"]["session"].get("messages"):
            messages = response["data"]["session"]["messages"]
            if messages and len(messages) > 0:
                # 获取助手的回复（通常是最后一条消息）
                for msg in reversed(messages):
                    if msg.get("role") == "assistant":
                        msg_content = msg.get("content", "")
                        
                        # 首先尝试解析为JSON
                        try:
                            parsed_content = json.loads(msg_content)
                            
                            # 检查是否有merged_file字段
                            if parsed_content and parsed_content.get("merged_file"):
                                file_id = parsed_content["merged_file"]
                                logging.info(f"道路病害服务从消息内容JSON中提取到merged_file: {file_id}")
                            
                            # 检查是否有output字段
                            if parsed_content and parsed_content.get("output"):
                                output_content = parsed_content["output"]
                                logging.info(f"道路病害服务从消息内容JSON中提取到output: {output_content}")
                            
                            # 如果没有output但有其他内容，可能整个JSON就是要显示的内容
                            if not output_content and not parsed_content.get("merged_file"):
                                output_content = msg_content
                        except json.JSONDecodeError:
                            # 不是JSON，检查是否包含文件ID
                            if "merged_file" in msg_content or "file:" in msg_content:
                                import re
                                # 匹配 "merged_file":"file:xxx" 或 "file:xxx" 格式
                                match = re.search(r'"merged_file"\s*:\s*"(file:[^"]+)"|file:([^<\s"]+)', msg_content)
                                if match:
                                    file_id = match.group(1) or match.group(2)
                                    logging.info(f"道路病害服务通过正则从文本中提取到文件ID: {file_id}")
                            
                            # 如果没有文件ID，将消息内容作为output
                            if not output_content and msg_content:
                                output_content = msg_content
                                if msg_content != "null" and len(msg_content.strip()) > 0:
                                    logging.info(f"道路病害服务使用消息内容作为output")
                        
                        # 找到一个助手消息后就退出循环
                        break
    except Exception as e:
        error_msg = f"道路病害服务提取响应数据异常: {str(e)}"
        logging.error(error_msg)
    
    # 确保文件ID格式正确
    if file_id and not file_id.startswith("file:"):
        if "<" in file_id:
            file_id = f"file:{file_id}"
        else:
            file_id = f"file:downloaded_file.docx<{file_id}>"
    
    return file_id, output_content

# API路由
@app.route('/health', methods=['GET'])
def health_check():
    """健康检查"""
    return jsonify({
        "status": "healthy",
        "service": "道路病害智能服务助手",
        "agent_id": AGENT_ID,
        "timestamp": datetime.now().isoformat()
    })

@app.route('/call-agent', methods=['POST'])
def call_agent():
    """调用智能体API"""
    try:
        data = request.get_json()
        user_input = data.get('user_input', '')
        session_id = data.get('session_id', str(uuid.uuid4()))
        additional_params = data.get('additional_params')
        
        if not user_input:
            return jsonify({
                "success": False,
                "error": "用户输入不能为空"
            }), 400
        
        # 调用智能体服务
        response = call_agent_service(user_input, session_id, additional_params)
        
        if "error" in response:
            return jsonify({
                "success": False,
                "error": response["error"],
                "session_id": session_id
            })
        
        # 提取响应数据
        file_id, output_content = extract_response_data(response)
        
        return jsonify({
            "success": True,
            "data": output_content if output_content else "智能体处理完成",
            "file_id": file_id,
            "session_id": session_id,
            "message": "道路病害智能体调用成功"
        })
        
    except Exception as e:
        logging.error(f"道路病害服务API调用异常: {str(e)}")
        return jsonify({
            "success": False,
            "error": f"服务异常: {str(e)}"
        }), 500

@app.route('/download-file', methods=['POST'])
def download_file():
    """下载文件"""
    try:
        data = request.get_json()
        file_id = data.get('file_id', '')

        if not file_id:
            return jsonify({
                "success": False,
                "error": "文件ID不能为空"
            }), 400

        # 调用文件下载服务
        file_content = download_file_from_platform(file_id)

        if file_content is None:
            return jsonify({
                "success": False,
                "error": "文件下载失败"
            })

        # 返回文件内容（base64编码）
        import base64
        file_content_b64 = base64.b64encode(file_content).decode('utf-8')

        # 从文件ID提取文件名
        import re
        match = re.match(r'file:([^<]+)', file_id)
        filename = match.group(1) if match else "道路病害分析报告.docx"

        # 确保文件名有效
        filename = "".join([c for c in filename if c.isalnum() or c in "._- "])
        if not filename:
            filename = "道路病害分析报告.docx"

        return jsonify({
            "success": True,
            "file_content": file_content_b64,
            "filename": filename,
            "message": "文件下载成功"
        })

    except Exception as e:
        logging.error(f"道路病害服务文件下载异常: {str(e)}")
        return jsonify({
            "success": False,
            "error": f"下载异常: {str(e)}"
        }), 500

def download_file_from_platform(file_id):
    """从平台下载文件内容"""
    try:
        logging.info(f"道路病害服务正在下载文件，ID: {file_id}")

        # 使用正确的下载API路径
        download_url = f"{API_BASE_URL}/open/api/v2/agent/file/download"

        # 确保文件ID格式正确
        original_file_id = file_id
        if file_id and isinstance(file_id, str):
            # 从file:xxx<yyy>格式中提取实际的文件ID (yyy部分)
            if file_id.startswith("file:") and "<" in file_id and ">" in file_id:
                try:
                    import re
                    match = re.search(r'file:[^<]*<([^>]+)>', file_id)
                    if match:
                        actual_file_id = match.group(1)
                        logging.info(f"道路病害服务从file:格式中提取实际文件ID: {actual_file_id}")
                        file_id = actual_file_id
                except Exception as e:
                    logging.warning(f"道路病害服务从file:格式提取文件ID失败: {str(e)}")
            elif file_id.startswith("file:"):
                file_id = file_id[5:]
                logging.info(f"道路病害服务去除file:前缀后的文件ID: {file_id}")

        # 获取认证头
        headers = get_auth_headers()

        # 准备请求体
        payload = {
            "id": file_id
        }

        # 使用无代理会话
        session = create_session()
        response = session.post(
            download_url,
            headers=headers,
            json=payload,
            timeout=REQUEST_TIMEOUT,
            verify=True
        )

        if response.status_code == 200:
            content = response.content
            if content and len(content) > 0:
                logging.info(f"道路病害服务文件下载成功! 大小: {len(content)} 字节")
                return content
            else:
                logging.error("道路病害服务文件内容为空")
                return None
        else:
            logging.error(f"道路病害服务文件下载失败: 状态码={response.status_code}")
            return None

    except Exception as e:
        logging.error(f"道路病害服务文件下载异常: {str(e)}")
        return None

@app.route('/quick-questions', methods=['GET'])
def get_quick_questions():
    """获取快速问题列表"""
    questions = [
        {
            "id": 1,
            "title": "道路病害类型",
            "question": "道路病害类型一共有哪些？",
            "category": "基础知识"
        },
        {
            "id": 2,
            "title": "片区情况",
            "question": "每个片区的病害面积情况和数量情况如何？",
            "category": "数据分析"
        },
        {
            "id": 3,
            "title": "道路情况TOP5",
            "question": "病害数量最多的前五个道路是什么",
            "category": "统计排名"
        },
        {
            "id": 4,
            "title": "生成分析报告",
            "question": "帮我生成一个道路病害分析报告",
            "category": "报告生成"
        }
    ]

    return jsonify({
        "success": True,
        "data": questions,
        "message": "获取快速问题成功"
    })

if __name__ == '__main__':
    print("=" * 60)
    print("🛣️  道路病害智能服务助手 API 服务启动")
    print("=" * 60)
    print(f"服务地址: http://localhost:8003")
    print(f"健康检查: http://localhost:8003/health")
    print(f"智能体ID: {AGENT_ID}")
    print("=" * 60)
    
    app.run(host='0.0.0.0', port=8003, debug=True)
