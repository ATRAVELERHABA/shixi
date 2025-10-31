#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
后端API服务 - 连接前端React应用和智能体服务
基于people.py的API实现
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

log_file = os.path.join(log_dir, f"api_server_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log")
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(log_file, encoding='utf-8'),
        logging.StreamHandler()
    ]
)

# 从环境变量加载配置信息
API_BASE_URL = os.getenv("API_BASE_URL", "https://www.das-ai.com")
APP_KEY = os.getenv("APP_KEY", "hengnaoUK_QHPSL0yBd5DMOAiBXNW9")
APP_SECRET = os.getenv("APP_SECRET", "frhozvq85j71fgvkxevrbzrfi29jkub1")
USER_APP_KEY = os.getenv("USER_APP_KEY", "hengnaoUK_QHPSL0yBd5DMOAiBXNW9")
AGENT_ID = os.getenv("AGENT_ID_people", "9a8bb8fe-c18f-4d5d-ada6-4c6186a996b2")

# 打印当前使用的配置信息
logging.info(f"当前使用的API_BASE_URL: {API_BASE_URL}")
logging.info(f"当前使用的AGENT_ID: {AGENT_ID}")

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
    session.trust_env = False
    session.proxies = {
        'http': None,
        'https': None
    }
    
    retry_strategy = Retry(
        total=3,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET", "POST"],
        backoff_factor=1
    )
    
    adapter = HTTPAdapter(max_retries=retry_strategy)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    
    return session

# 生成HMACSHA256签名
def generate_signature():
    timestamp = str(int(time.time() * 1000))
    message = f"{timestamp}\n{APP_SECRET}\n{APP_KEY}"
    signature = hmac.new(
        APP_SECRET.encode('utf-8'),
        message.encode('utf-8'),
        hashlib.sha256
    ).digest()
    signature_b64 = base64.b64encode(signature).decode('utf-8')
    return timestamp, signature_b64

# 生成认证头
def get_auth_headers(content_type="application/json"):
    timestamp, signature = generate_signature()
    headers = {
        "appKey": APP_KEY,
        "sign": f"{timestamp}{signature}",
        "Content-Type": content_type,
    }
    return headers

# 调用智能体服务
def call_agent(user_input, session_id, additional_params=None):
    """调用平台智能体服务"""
    agent_url = f"{API_BASE_URL}/open/api/v2/agent/execute"
    
    headers = get_auth_headers()
    
    # 准备结构化输入参数
    inputs = {
        "input": user_input
    }
    
    # 合并额外参数
    if additional_params:
        inputs.update(additional_params)
    
    # 准备请求体
    payload = {
        "id": AGENT_ID,
        "sid": session_id,
        "inputs": inputs
    }
    
    try:
        logging.info(f"调用智能体 - 用户输入: {user_input}")
        logging.info(f"请求体: {json.dumps(payload, ensure_ascii=False)}")
        
        start_time = time.time()
        session = create_session()
        response = session.post(
            agent_url, 
            headers=headers, 
            json=payload,
            timeout=REQUEST_TIMEOUT,
            verify=True
        )
        
        elapsed_time = time.time() - start_time
        logging.info(f"智能体调用完成，耗时: {elapsed_time:.2f}秒")
        
        response_data = response.json()
        logging.info(f"智能体响应: {json.dumps(response_data, ensure_ascii=False, indent=2)}")
        
        if response.status_code == 200 and response_data.get("code") == 0:
            return {"success": True, "data": response_data}
        else:
            error_message = f"错误代码: {response_data.get('code')}, 消息: {response_data.get('message', '未知错误')}"
            logging.error(f"调用智能体失败: {error_message}")
            return {"success": False, "error": error_message}
            
    except requests.exceptions.Timeout:
        error_msg = f"调用智能体超时 (>{REQUEST_TIMEOUT}秒)"
        logging.error(error_msg)
        return {"success": False, "error": error_msg}
    except Exception as e:
        error_msg = f"调用智能体异常: {str(e)}"
        logging.error(f"{error_msg}\n{traceback.format_exc()}")
        return {"success": False, "error": error_msg}

# 从响应中提取output内容
def extract_response_data(response):
    """从智能体响应中提取output内容"""
    output_content = None
    
    try:
        # 检查data.results字段中是否有output
        if response and response.get("data"):
            if response["data"].get("results"):
                if response["data"]["results"].get("output"):
                    output_content = response["data"]["results"]["output"]
                    logging.info(f"从results中提取到output内容: {output_content}")
        
        # 检查session.messages中的内容
        if not output_content and response and response.get("data") and response["data"].get("session") and response["data"]["session"].get("messages"):
            messages = response["data"]["session"]["messages"]
            if messages and len(messages) > 0:
                for msg in reversed(messages):
                    if msg.get("role") == "assistant":
                        msg_content = msg.get("content", "")
                        
                        try:
                            parsed_content = json.loads(msg_content)
                            if parsed_content and parsed_content.get("output"):
                                output_content = parsed_content["output"]
                                logging.info(f"从消息内容JSON中提取到output: {output_content}")
                            if not output_content:
                                output_content = msg_content
                        except json.JSONDecodeError:
                            if not output_content and msg_content:
                                output_content = msg_content
                                if msg_content != "null" and len(msg_content.strip()) > 0:
                                    logging.info(f"使用消息内容作为output: {output_content}")
                        break
                        
    except Exception as e:
        error_msg = f"提取响应数据异常: {str(e)}"
        logging.error(f"{error_msg}\n{traceback.format_exc()}")
    
    return output_content

# API路由

@app.route('/health', methods=['GET'])
def health_check():
    """健康检查"""
    return jsonify({
        "success": True,
        "message": "API服务运行正常",
        "timestamp": datetime.now().isoformat(),
        "agent_id": AGENT_ID
    })

@app.route('/call-agent', methods=['POST'])
def api_call_agent():
    """调用智能体API"""
    try:
        data = request.get_json()
        
        if not data:
            return jsonify({
                "success": False,
                "error": "请求体不能为空"
            }), 400
        
        user_input = data.get('user_input', '').strip()
        # 确保session_id是UUID格式
        session_id = data.get('session_id')
        if not session_id:
            session_id = str(uuid.uuid4())
        else:
            # 验证是否为有效的UUID格式
            try:
                uuid.UUID(session_id)
            except ValueError:
                # 如果不是有效UUID，生成新的
                session_id = str(uuid.uuid4())
                logging.warning(f"无效的session_id格式，已生成新的UUID: {session_id}")
        
        additional_params = data.get('additional_params')
        
        if not user_input:
            return jsonify({
                "success": False,
                "error": "用户输入不能为空"
            }), 400
        
        # 调用智能体
        result = call_agent(user_input, session_id, additional_params)
        
        if result["success"]:
            # 提取响应内容
            output_content = extract_response_data(result["data"])
            
            return jsonify({
                "success": True,
                "data": output_content or "智能体未返回有效回复",
                "message": "调用成功",
                "session_id": session_id
            })
        else:
            return jsonify({
                "success": False,
                "error": result["error"]
            }), 500
            
    except Exception as e:
        error_msg = f"API调用异常: {str(e)}"
        logging.error(f"{error_msg}\n{traceback.format_exc()}")
        return jsonify({
            "success": False,
            "error": error_msg
        }), 500

@app.route('/quick-questions', methods=['GET'])
def get_quick_questions():
    """获取快速问题建议"""
    questions = [
        {
            "title": "道路病害类型",
            "description": "了解各种道路病害的分类和特征",
            "question": "道路病害类型一共有哪些？"
        },
        {
            "title": "片区情况分析", 
            "description": "查看各片区的病害分布情况",
            "question": "每个片区的病害面积情况和数量情况如何？"
        },
        {
            "title": "道路排名统计",
            "description": "获取病害最严重的道路排名", 
            "question": "病害数量最多的前五个道路是什么"
        },
        {
            "title": "生成分析报告",
            "description": "自动生成详细的病害分析报告",
            "question": "帮我生成一个报告"
        }
    ]
    
    return jsonify({
        "success": True,
        "data": questions
    })

if __name__ == '__main__':
    port = int(os.getenv('PORT_HN', 8001))
    debug = os.getenv('DEBUG', 'False').lower() == 'true'
    
    logging.info(f"启动API服务器，端口: {port}, 调试模式: {debug}")
    app.run(host='0.0.0.0', port=port, debug=debug)

