#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from flask import Flask, request, jsonify
from flask_cors import CORS
import os
import uuid
import json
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

log_file = os.path.join(log_dir, f"coze_api_server_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log")
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(log_file, encoding='utf-8'),
        logging.StreamHandler()
    ]
)

# -------------------------- Coze 核心配置（需在.env中填写） --------------------------
COZE_API_BASE_URL = os.getenv("COZE_API_BASE_URL", "https://api.coze.cn")
COZE_PAT = os.getenv("COZE_PAT","pat_svwxCf6B2mvhVBcYHVt4jD2K0xA9USkncWLsd87X9IM8V2FEZXEINti4mQW8qVWf")
COZE_AGENT_ID = os.getenv("COZE_AGENT_ID","7550566461615063083")

if not COZE_PAT or not COZE_AGENT_ID:
    logging.critical("【致命错误】Coze关键配置缺失！请在.env文件中配置COZE_PAT和COZE_AGENT_ID")
    raise ValueError("COZE_PAT和COZE_AGENT_ID为必填项，需在.env文件中配置")

logging.info(f"【Coze配置】API基础地址: {COZE_API_BASE_URL}")
logging.info(f"【Coze配置】智能体ID: {COZE_AGENT_ID}")
logging.info(f"【Coze配置】令牌有效性: {'已配置' if COZE_PAT.startswith('pat_') else '格式错误'}")

# -------------------------- 通用请求配置 --------------------------
os.environ['HTTP_PROXY'] = ''
os.environ['HTTPS_PROXY'] = ''
os.environ['http_proxy'] = ''
os.environ['https_proxy'] = ''

REQUEST_TIMEOUT = 600

def create_session():
    session = requests.Session()
    session.trust_env = False
    session.proxies = {'http': None, 'https': None}
    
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

def get_coze_auth_headers():
    return {
        "Authorization": f"Bearer {COZE_PAT}",
        "Content-Type": "application/json",
        "Accept": "application/json"
    }

# -------------------------- Coze核心功能：发起对话 --------------------------
def coze_post_chat(user_input, conversation_id=None):
    post_url = f"{COZE_API_BASE_URL}/v3/chat"
    headers = get_coze_auth_headers()

    usid = "12345"

    payload = {
        "bot_id": COZE_AGENT_ID,
        "user_id": usid,
        "auto_save_history": True,  # 关键：强制保存对话历史
        "additional_messages": [
            {
                "role": "user",
                "content": user_input,
                "content_type": "text"
            }
        ],
        "conversation_id": conversation_id  # 续聊时传入已有会话ID
    }

    try:
        logging.info(f"【Coze POST】发起对话 - 用户输入: {user_input}")
        logging.info(f"【Coze POST】会话ID: {conversation_id if conversation_id else '新对话'}")
        logging.info(f"【Coze POST】请求体: {json.dumps(payload, ensure_ascii=False)}")
        
        start_time = time.time()
        session = create_session()
        response = session.post(
            post_url,
            headers=headers,
            json=payload,
            timeout=REQUEST_TIMEOUT,
            verify=True
        )
        
        response_content = response.content.decode("utf-8")
        response_data = json.loads(response_content)
        elapsed_time = time.time() - start_time
        
        logging.info(f"【Coze POST】响应耗时: {elapsed_time:.2f}秒")
        logging.info(f"【Coze POST】响应状态码: {response.status_code}")
        logging.info(f"【Coze POST】响应数据: {json.dumps(response_data, ensure_ascii=False, indent=2)}")
        
        if response.status_code == 200 and response_data.get("code") == 0:
            data = response_data.get("data", {})
            return {
                "success": True,
                "data": {
                    "conversation_id": data.get("conversation_id"),  # 提取会话ID
                    "chat_id": data.get("id"),  # 提取聊天ID（Coze响应中为data.id）
                    "reply": "对话已发起，需轮询/v3/chat/message/list获取回复"
                }
            }
        else:
            error_msg = f"【Coze POST错误】状态码: {response.status_code}, 错误码: {response_data.get('code')}, 提示: {response_data.get('msg', '未知错误')}"
            logging.error(error_msg)
            return {"success": False, "error": error_msg}
            
    except requests.exceptions.Timeout:
        error_msg = f"【Coze POST超时】请求超过{REQUEST_TIMEOUT}秒"
        logging.error(error_msg)
        return {"success": False, "error": error_msg}
    except Exception as e:
        error_msg = f"【Coze POST异常】{str(e)}"
        logging.error(f"{error_msg}\n{traceback.format_exc()}")
        return {"success": False, "error": error_msg}

# -------------------------- Coze核心功能：轮询获取回复（调用 /v3/chat/message/list） --------------------------
def coze_retrieve_chat(conversation_id, chat_id):
    retrieve_url = f"{COZE_API_BASE_URL}/v3/chat/message/list"
    params = {
        "conversation_id": conversation_id,
        "chat_id": chat_id
    }
    headers = get_coze_auth_headers()

    try:
        logging.info(f"【Coze GET】轮询消息列表 - 会话ID: {conversation_id}, 聊天ID: {chat_id}")
        session = create_session()
        response = session.get(
            retrieve_url,
            headers=headers,
            params=params,
            timeout=REQUEST_TIMEOUT,
            verify=True
        )
        
        response_content = response.content.decode("utf-8")
        response_data = json.loads(response_content)
        logging.info(f"【Coze GET】原始响应: {json.dumps(response_data, ensure_ascii=False)}")  # 新增：打印原始响应，方便调试
        
        # -------------------------- 关键修复：增加类型判断 --------------------------
        if response.status_code == 200 and response_data.get("code") == 0:
            # 先判断 data 类型，确保是字典再调用 get()
            data = response_data.get("data", {})
            if isinstance(data, dict):  # 确认 data 是字典
                messages = data.get("messages", [])
            else:  # 如果 data 是列表/其他类型，默认空列表
                messages = []
            
            # 提取智能体回复
            assistant_reply = ""
            for msg in messages:
                # 再次判断 msg 是字典，避免列表嵌套导致报错
                if isinstance(msg, dict) and msg.get("role") == "assistant":
                    assistant_reply = msg.get("content", "")
                    break

            return {
                "success": True,
                "data": {
                    "reply": assistant_reply,
                    "all_messages": messages,
                    "raw_response": response_data  # 返回原始响应，方便调试
                }
            }
        else:
            error_msg = f"【Coze GET错误】状态码: {response.status_code}, 错误码: {response_data.get('code')}, 提示: {response_data.get('msg', '未知错误')}"
            logging.error(error_msg)
            return {"success": False, "error": error_msg}
            
    except requests.exceptions.Timeout:
        return {"success": False, "error": f"【Coze GET超时】请求超过{REQUEST_TIMEOUT}秒"}
    except Exception as e:
        error_msg = f"【Coze GET异常】{str(e)}"
        logging.error(f"{error_msg}\n{traceback.format_exc()}")
        return {"success": False, "error": error_msg}

# -------------------------- API路由 --------------------------
@app.route('/health', methods=['GET'])
def health_check():
    return jsonify({
        "success": True,
        "message": "Coze API服务运行正常",
        "timestamp": datetime.now().isoformat(),
        "coze_agent_id": COZE_AGENT_ID,
        "coze_api_base_url": COZE_API_BASE_URL,
        "service_port": os.getenv('PORT_COZE', 8002)
    })

@app.route('/coze/call-agent', methods=['POST'])
def api_coze_post():
    try:
        data = request.get_json()
        if not data:
            return jsonify({"success": False, "error": "请求体不能为空（需JSON格式）"}), 400
        
        user_input = data.get('user_input', '').strip()
        conversation_id = data.get('conversation_id')
        
        if not user_input:
            return jsonify({"success": False, "error": "用户输入不能为空"}), 400
        
        coze_result = coze_post_chat(user_input, conversation_id)
        if coze_result["success"]:
            return jsonify({
                "success": True,
                "message": "Coze对话发起成功",
                "data": coze_result["data"]
            })
        else:
            return jsonify({"success": False, "error": coze_result["error"]}), 500
            
    except Exception as e:
        error_msg = f"【接口异常】Coze POST接口调用失败: {str(e)}"
        logging.error(f"{error_msg}\n{traceback.format_exc()}")
        return jsonify({"success": False, "error": error_msg}), 500

@app.route('/coze/retrieve-chat', methods=['GET'])
def api_coze_retrieve():
    try:
        conversation_id = request.args.get('conversation_id')
        chat_id = request.args.get('chat_id')
        
        if not conversation_id or not chat_id:
            return jsonify({
                "success": False,
                "error": "缺少必传参数！需在URL后拼接 conversation_id 和 chat_id"
            }), 400
        
        coze_result = coze_retrieve_chat(conversation_id, chat_id)
        if coze_result["success"]:
            return jsonify({
                "success": True,
                "message": "Coze回复轮询成功",
                "data": coze_result["data"]
            })
        else:
            return jsonify({"success": False, "error": coze_result["error"]}), 500
            
    except Exception as e:
        error_msg = f"【接口异常】Coze GET接口调用失败: {str(e)}"
        logging.error(f"{error_msg}\n{traceback.format_exc()}")
        return jsonify({"success": False, "error": error_msg}), 500

# -------------------------- 新增：自动化对话接口（供前端调用） --------------------------
@app.route('/coze/auto-chat', methods=['POST'])
def api_auto_chat():
    """
    前端调用此接口，传递user_input，后端自动完成：
    1. 发起对话（POST）
    2. 轮询回复（GET）
    3. 返回智能体回复
    """
    try:
        # 1. 接收前端传递的 user_input
        data = request.get_json()
        user_input = data.get("user_input", "").strip()
        if not user_input:
            return jsonify({"success": False, "error": "请输入提问内容"}), 400

        # 2. 自动发起对话（复用 coze_post_chat 函数）
        post_result = coze_post_chat(user_input)
        if not post_result["success"]:
            return jsonify({"success": False, "error": f"发起对话失败：{post_result['error']}"}), 500
        
        cid = post_result["data"]["conversation_id"]
        chatid = post_result["data"]["chat_id"]
        logging.info(f"【自动对话】发起成功，cid: {cid}, chatid: {chatid}")

        # 3. 自动轮询回复（复用 coze_retrieve_chat 函数，轮询逻辑）
        poll_interval = 3  # 轮询间隔（秒）
        max_poll_times = 150  # 最大轮询次数
        for _ in range(max_poll_times):
            time.sleep(poll_interval)
            get_result = coze_retrieve_chat(cid, chatid)
            
            if get_result["success"]:
                # 提取智能体回复（从 raw_response.data 中找 answer 类型）
                raw_response = get_result["data"]["raw_response"]
                all_messages = raw_response.get("data", [])
                for msg in all_messages:
                    if msg.get("role") == "assistant" and msg.get("type") == "answer":
                        return jsonify({
                            "success": True,
                            "data": {"reply": msg.get("content", "").strip()}
                        })
        
        # 4. 超过轮询次数
        return jsonify({"success": False, "error": "轮询超时，未获取到回复"}), 504

    except Exception as e:
        error_msg = f"自动对话异常：{str(e)}"
        logging.error(f"{error_msg}\n{traceback.format_exc()}")
        return jsonify({"success": False, "error": error_msg}), 500

# -------------------------- 服务启动入口 --------------------------
if __name__ == '__main__':
    port = int(os.getenv('PORT_COZE', 8005))
    debug = os.getenv('DEBUG', 'False').lower() == 'true'
    
    logging.info(f"【服务启动】Coze API服务器即将启动 - 端口: {port}, 调试模式: {debug}")
    logging.info(f"【服务启动】访问健康检查: http://127.0.0.1:{port}/health")
    
    app.run(host='0.0.0.0', port=port, debug=debug)