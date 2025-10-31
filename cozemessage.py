#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from flask import Flask, request, jsonify
from flask_cors import CORS
import os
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

# 创建Flask应用 & 允许跨域
app = Flask(__name__)
CORS(app, resources=r'/*', supports_credentials=True)

# 配置日志
log_dir = "logs"
if not os.path.exists(log_dir):
    os.makedirs(log_dir)
log_file = os.path.join(log_dir, f"coze_api_server_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log")
logging.basicConfig(
    level=logging.DEBUG,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[logging.FileHandler(log_file, encoding='utf-8'), logging.StreamHandler()]
)

# -------------------------- Coze核心配置 --------------------------
COZE_API_BASE_URL = os.getenv("COZE_API_BASE_URL", "https://api.coze.cn")
COZE_PAT = os.getenv("COZE_PAT", "pat_svwxCf6B2mvhVBcYHVt4jD2K0xA9USkncWLsd87X9IM8V2FEZXEINti4mQW8qVWf")
COZE_AGENT_ID = os.getenv("COZE_AGENT_ID", "7550566461615063083")
COZE_REPORT_AGENT_ID = os.getenv("COZE_REPORT_AGENT_ID", "7549555712662323246")
FIXED_USER_ID = "fixed_user_123"

# 校验必填项
if not COZE_PAT or not COZE_AGENT_ID:
    logging.critical("请在.env配置COZE_PAT和COZE_AGENT_ID！")
    raise ValueError("COZE_PAT/COZE_AGENT_ID为必填项")

# -------------------------- 通用工具 --------------------------
REQUEST_TIMEOUT = 600
def create_session():
    session = requests.Session()
    session.trust_env = False
    retry = Retry(total=3, status_forcelist=[429, 500, 502, 503, 504], backoff_factor=1)
    session.mount("http://", HTTPAdapter(max_retries=retry))
    session.mount("https://", HTTPAdapter(max_retries=retry))
    return session

def get_coze_headers():
    return {
        "Authorization": f"Bearer {COZE_PAT}",
        "Content-Type": "application/json",
        "Accept": "application/json"
    }

# -------------------------- 发起对话（统一逻辑，报告/问答共用） --------------------------
def coze_post_chat(user_input, conversation_id=None, agent_id=None):
    target_agent = agent_id or COZE_AGENT_ID
    if not target_agent:
        return {"success": False, "error": "智能体ID未配置"}

    url = f"{COZE_API_BASE_URL}/v3/chat"
    headers = get_coze_headers()
    # 统一请求结构：报告/问答接口使用完全相同的消息格式
    payload = {
        "bot_id": target_agent,
        "user_id": FIXED_USER_ID,
        "auto_save_history": True,
        "additional_messages": [{"role": "user", "content": user_input, "content_type": "text"}],
        "conversation_id": conversation_id
    }

    try:
        session = create_session()
        resp = session.post(url, headers=headers, json=payload, timeout=REQUEST_TIMEOUT)
        resp_data = resp.json()
        
        if resp.status_code == 200 and resp_data.get("code") == 0:
            data = resp_data["data"]
            return {
                "success": True,
                "data": {"conversation_id": data["conversation_id"], "chat_id": data["id"]}
            }
        return {"success": False, "error": resp_data.get("msg", "Coze接口异常")}
    except Exception as e:
        return {"success": False, "error": str(e)}

# -------------------------- 轮询回复（统一逻辑，报告/问答共用） --------------------------
def coze_retrieve_chat(conversation_id, chat_id, agent_id):
    url = f"{COZE_API_BASE_URL}/v3/chat/message/list"
    params = {"conversation_id": conversation_id, "chat_id": chat_id}
    headers = get_coze_headers()

    try:
        session = create_session()
        resp = session.get(url, headers=headers, params=params, timeout=REQUEST_TIMEOUT)
        raw_resp = resp.json()
        
        if resp.status_code == 200 and raw_resp.get("code") == 0:
            return {
                "success": True,
                "data": {"raw_response": raw_resp}
            }
        return {"success": False, "error": raw_resp.get("msg", "轮询接口异常")}
    except Exception as e:
        return {"success": False, "error": str(e)}

# -------------------------- 报告生成接口（与问答接口逻辑完全一致） --------------------------
@app.route('/coze/call-report-agent', methods=['POST'])
def api_call_report_agent():
    try:
        data = request.get_json()
        user_input = data.get("user_input", "").strip()
        if not user_input:
            return jsonify({"success": False, "error": "请传入报告需求"}), 400

        # 1. 发起对话（与问答接口完全相同的调用方式）
        post_result = coze_post_chat(
            user_input, 
            data.get("conversation_id"), 
            COZE_REPORT_AGENT_ID  # 仅智能体ID不同，其他参数一致
        )
        if not post_result["success"]:
            return jsonify({"success": False, "error": post_result["error"]}), 500
        
        cid = post_result["data"]["conversation_id"]
        chatid = post_result["data"]["chat_id"]

        # 2. 轮询结果（仅轮询次数更多，适配报告生成耗时，其他逻辑与问答一致）
        max_poll_times = 120  # 报告生成可能更慢，延长至180秒（问答是15次×3秒=45秒）
        poll_interval = 3
        for _ in range(max_poll_times):
            time.sleep(poll_interval)
            get_result = coze_retrieve_chat(cid, chatid, COZE_REPORT_AGENT_ID)
            
            if get_result["success"]:
                raw_data = get_result["data"]["raw_response"].get("data", [])
                # 提取最终结果（与问答接口相同的判断逻辑：assistant的answer类型消息）
                for msg in raw_data:
                    if (msg.get("role") == "assistant" and 
                        msg.get("type") == "answer" and 
                        not msg.get("content", "").startswith("[{")):  # 排除工具调用指令
                        return jsonify({
                            "success": True,
                            "data": {"report": msg.get("content", "").strip()}
                        })
        
        return jsonify({"success": False, "error": "报告生成超时，请重试"}), 504

    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

# -------------------------- 问答接口（基准逻辑，未修改） --------------------------
@app.route('/coze/auto-chat', methods=['POST'])
def api_auto_chat():
    try:
        data = request.get_json()
        user_input = data.get("user_input", "").strip()
        if not user_input:
            return jsonify({"success": False, "error": "请输入内容"}), 400

        # 1. 发起对话（与报告接口逻辑一致）
        post_result = coze_post_chat(user_input)
        if not post_result["success"]:
            return jsonify({"success": False, "error": post_result["error"]}), 500
        cid, chatid = post_result["data"]["conversation_id"], post_result["data"]["chat_id"]

        # 2. 轮询结果（与报告接口逻辑一致，仅次数不同）
        max_poll_times = 30
        poll_interval = 3
        for _ in range(max_poll_times):
            time.sleep(poll_interval)
            get_result = coze_retrieve_chat(cid, chatid, COZE_AGENT_ID)
            if get_result["success"]:
                raw_data = get_result["data"]["raw_response"].get("data", [])
                for msg in raw_data:
                    if msg.get("role") == "assistant" and msg.get("type") == "answer":
                        return jsonify({"success": True, "data": {"reply": msg.get("content", "").strip()}})
        
        return jsonify({"success": False, "error": "轮询超时"}), 504

    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

# -------------------------- 基础路由 --------------------------
@app.route('/health', methods=['GET'])
def health_check():
    return jsonify({"success": True, "port": os.getenv('PORT_COZE', 8005)})

@app.route('/coze/call-agent', methods=['POST'])
def api_post():
    data = request.get_json()
    if not data or not data.get("user_input"):
        return jsonify({"success": False, "error": "缺少user_input"}), 400
    return jsonify(coze_post_chat(data["user_input"], data.get("conversation_id")))

@app.route('/coze/retrieve-chat', methods=['GET'])
def api_get():
    cid = request.args.get("conversation_id")
    chatid = request.args.get("chat_id")
    if not cid or not chatid:
        return jsonify({"success": False, "error": "缺少会话ID"}), 400
    return jsonify(coze_retrieve_chat(cid, chatid, COZE_AGENT_ID))

if __name__ == '__main__':
    port = int(os.getenv('PORT_COZE', 8005))
    debug = os.getenv('DEBUG', 'False').lower() == 'true'
    app.run(host='0.0.0.0', port=port, debug=debug)