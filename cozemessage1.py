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
        
        # 记录发送请求的详细信息
        logging.info(f"【发起对话】发送请求到: {url}")
        logging.info(f"【发起对话】请求头: {headers}")
        logging.info(f"【发起对话】请求体: {json.dumps(payload, ensure_ascii=False, indent=2)}")
        
        resp = session.post(url, headers=headers, json=payload, timeout=REQUEST_TIMEOUT)
        resp_data = resp.json()
        
        # 记录收到的响应
        logging.info(f"【发起对话】响应状态码: {resp.status_code}")
        logging.info(f"【发起对话】响应内容: {json.dumps(resp_data, ensure_ascii=False, indent=2)}")
        
        if resp.status_code == 200 and resp_data.get("code") == 0:
            data = resp_data["data"]
            result = {
                "success": True,
                "data": {"conversation_id": data["conversation_id"], "chat_id": data["id"]}
            }
            logging.info(f"【发起对话】成功返回: {json.dumps(result, ensure_ascii=False, indent=2)}")
            return result
        else:
            error_msg = resp_data.get("msg", "Coze接口异常")
            logging.error(f"【发起对话】失败: {error_msg}")
            return {"success": False, "error": error_msg}
    except Exception as e:
        logging.error(f"【发起对话】异常: {str(e)}")
        return {"success": False, "error": str(e)}

# -------------------------- 轮询回复（统一逻辑，报告/问答共用） --------------------------
def coze_retrieve_chat(conversation_id, chat_id, agent_id):
    url = f"{COZE_API_BASE_URL}/v3/chat/message/list"
    params = {"conversation_id": conversation_id, "chat_id": chat_id}
    headers = get_coze_headers()

    try:
        session = create_session()
        
        # 记录轮询请求的详细信息
        logging.info(f"【轮询回复】发送请求到: {url}")
        logging.info(f"【轮询回复】请求头: {headers}")
        logging.info(f"【轮询回复】请求参数: {params}")
        
        resp = session.get(url, headers=headers, params=params, timeout=REQUEST_TIMEOUT)
        raw_resp = resp.json()
        
        # 记录轮询响应
        logging.info(f"【轮询回复】响应状态码: {resp.status_code}")
        logging.info(f"【轮询回复】响应内容: {json.dumps(raw_resp, ensure_ascii=False, indent=2)}")
        
        if resp.status_code == 200 and raw_resp.get("code") == 0:
            result = {
                "success": True,
                "data": {"raw_response": raw_resp}
            }
            logging.info(f"【轮询回复】成功返回")
            return result
        else:
            error_msg = raw_resp.get("msg", "轮询接口异常")
            logging.error(f"【轮询回复】失败: {error_msg}")
            return {"success": False, "error": error_msg}
    except Exception as e:
        logging.error(f"【轮询回复】异常: {str(e)}")
        return {"success": False, "error": str(e)}

# -------------------------- 从消息列表抽取助手完整文本 --------------------------
def extract_assistant_text(raw_messages):
    """将同一次轮询返回的所有 assistant 片段合并为完整文本。
    同时兼容 answer 与 function_call 的 output 字段。
    """
    if not isinstance(raw_messages, list):
        logging.warning("【文本提取】raw_messages 不是列表类型")
        return ""

    # 依据 created_at 升序，尽量保持语义顺序
    try:
        sorted_msgs = sorted(raw_messages, key=lambda m: m.get("created_at", 0))
    except Exception:
        sorted_msgs = raw_messages

    logging.info(f"【文本提取】处理 {len(sorted_msgs)} 条消息")
    
    parts = []
    for i, msg in enumerate(sorted_msgs):
        if not isinstance(msg, dict):
            logging.warning(f"【文本提取】消息 {i} 不是字典类型: {msg}")
            continue
        if msg.get("role") != "assistant":
            continue

        mtype = msg.get("type")
        content = (msg.get("content") or "").strip()
        
        logging.info(f"【文本提取】消息 {i}: role={msg.get('role')}, type={mtype}, content_length={len(content)}")

        # function_call: content 为 JSON 字符串，提取 output
        if mtype == "function_call" and content:
            try:
                payload = json.loads(content)
                # 检查是否是工具调用信息（包含name, arguments等字段）
                if "name" in payload and "arguments" in payload:
                    logging.info(f"【文本提取】检测到工具调用: {payload.get('name', 'unknown')}")
                    # 这是工具调用，不是输出内容，跳过
                    continue
                # 尝试提取output字段
                output = (payload.get("output") or "").strip()
                if output:
                    parts.append(output)
                    logging.info(f"【文本提取】提取 function_call output: {output[:100]}...")
            except Exception as e:
                logging.warning(f"【文本提取】解析 function_call 失败: {e}")
                # 如果JSON解析失败，检查是否是工具调用格式
                if '"name"' in content and '"arguments"' in content:
                    logging.info("【文本提取】检测到工具调用格式，跳过")
                    continue
                # 如果JSON解析失败，尝试直接使用content
                if content and len(content) > 10:  # 避免太短的内容
                    parts.append(content)
                    logging.info(f"【文本提取】使用 function_call 原始内容: {content[:100]}...")
                continue
        # answer: 直接取 content（过滤可能的工具调用标记）
        elif mtype == "answer" and not content.startswith("[{"):
            if content:
                parts.append(content)
                logging.info(f"【文本提取】提取 answer content: {content[:100]}...")
        # 处理其他类型的assistant消息
        elif mtype and mtype not in ["answer", "function_call"] and content:
            if len(content) > 10:  # 避免太短的内容
                parts.append(content)
                logging.info(f"【文本提取】提取 {mtype} 内容: {content[:100]}...")

    result = "\n".join([p for p in parts if p])
    
    # 如果结果太短，尝试从所有消息中提取更多内容
    if len(result) < 50:
        logging.warning(f"【文本提取】提取内容过短({len(result)}字符)，尝试备用提取方法")
        backup_parts = []
        for i, msg in enumerate(sorted_msgs):
            if not isinstance(msg, dict) or msg.get("role") != "assistant":
                continue
            content = (msg.get("content") or "").strip()
            if content and len(content) > 20:  # 降低长度要求
                # 检查是否是工具调用信息
                if '"name"' in content and '"arguments"' in content:
                    logging.info(f"【文本提取】备用提取跳过工具调用消息 {i}")
                    continue
                backup_parts.append(content)
                logging.info(f"【文本提取】备用提取消息 {i}: {content[:100]}...")
        
        if backup_parts:
            result = "\n".join(backup_parts)
            logging.info(f"【文本提取】备用提取结果长度: {len(result)}")
    
    logging.info(f"【文本提取】最终提取文本长度: {len(result)}")
    return result

# -------------------------- 报告生成接口（与问答接口逻辑完全一致） --------------------------
@app.route('/coze/call-report-agent', methods=['POST'])
def api_call_report_agent():
    try:
        data = request.get_json()
        user_input = data.get("user_input", "").strip()
        
        logging.info(f"【报告生成】收到请求: {json.dumps(data, ensure_ascii=False, indent=2)}")
        
        if not user_input:
            logging.error("【报告生成】缺少用户输入")
            return jsonify({"success": False, "error": "请传入报告需求"}), 400

        # 1. 发起对话（与问答接口完全相同的调用方式）
        logging.info(f"【报告生成】开始发起对话，智能体ID: {COZE_REPORT_AGENT_ID}")
        post_result = coze_post_chat(
            user_input, 
            data.get("conversation_id"), 
            COZE_REPORT_AGENT_ID  # 仅智能体ID不同，其他参数一致
        )
        
        logging.info(f"【报告生成】发起对话结果: {json.dumps(post_result, ensure_ascii=False, indent=2)}")
        
        if not post_result["success"]:
            logging.error(f"【报告生成】发起对话失败: {post_result['error']}")
            return jsonify({"success": False, "error": post_result["error"]}), 500
        
        cid = post_result["data"]["conversation_id"]
        chatid = post_result["data"]["chat_id"]
        logging.info(f"【报告生成】会话信息 - conversation_id: {cid}, chat_id: {chatid}")

        # 2. 轮询结果（聚合所有片段，等待内容稳定后一次性返回，避免前端看到半截）
        max_poll_times = 120
        poll_interval = 3
        last_len = 0
        stable_count = 0  # 连续稳定次数
        
        logging.info(f"【报告生成】开始轮询，最多 {max_poll_times} 次，间隔 {poll_interval} 秒")
        
        for poll_count in range(max_poll_times):
            time.sleep(poll_interval)
            logging.info(f"【报告生成】第 {poll_count + 1} 次轮询")
            
            get_result = coze_retrieve_chat(cid, chatid, COZE_REPORT_AGENT_ID)
            logging.info(f"【报告生成】轮询结果: {json.dumps(get_result, ensure_ascii=False, indent=2)}")

            if get_result.get("success"):
                raw_data = get_result["data"]["raw_response"].get("data", [])
                logging.info(f"【报告生成】原始数据: {json.dumps(raw_data, ensure_ascii=False, indent=2)}")
                full_text = extract_assistant_text(raw_data)
                cur_len = len(full_text)
                logging.info(f"【报告生成】聚合长度: {cur_len}, 上次长度: {last_len}, 稳定次数: {stable_count}")
                logging.info(f"【报告生成】当前聚合内容: {full_text[:200]}...")

                if cur_len > 0:
                    if cur_len == last_len:
                        stable_count += 1
                        logging.info(f"【报告生成】内容长度未变化，稳定次数: {stable_count}")
                    else:
                        stable_count = 0
                        logging.info(f"【报告生成】内容长度变化: {last_len} -> {cur_len}")
                    last_len = cur_len

                    # 连续两次无新增，且内容长度合理，认为稳定完成
                    if stable_count >= 2 and cur_len >= 50:  # 最小长度50字符
                        logging.info(f"【报告生成】内容稳定，返回结果，最终长度: {cur_len}")
                        return jsonify({
                            "success": True,
                            "data": {"report": full_text.strip()}
                        })
                    elif stable_count >= 2 and cur_len < 50:
                        logging.warning(f"【报告生成】内容过短({cur_len}字符)，继续等待更多内容")
                        stable_count = 0  # 重置稳定计数，继续等待
                else:
                    logging.info("【报告生成】暂无内容，继续等待")

        logging.error("【报告生成】轮询超时")
        return jsonify({"success": False, "error": "报告生成超时，请重试"}), 504

    except Exception as e:
        logging.error(f"【报告生成】异常: {str(e)}")
        return jsonify({"success": False, "error": str(e)}), 500

# -------------------------- 问答接口（基准逻辑，未修改） --------------------------
@app.route('/coze/auto-chat', methods=['POST'])
def api_auto_chat():
    try:
        data = request.get_json()
        user_input = data.get("user_input", "").strip()
        
        logging.info(f"【问答接口】收到请求: {json.dumps(data, ensure_ascii=False, indent=2)}")
        
        if not user_input:
            logging.error("【问答接口】缺少用户输入")
            return jsonify({"success": False, "error": "请输入内容"}), 400

        # 1. 发起对话（与报告接口逻辑一致）
        logging.info(f"【问答接口】开始发起对话，智能体ID: {COZE_AGENT_ID}")
        post_result = coze_post_chat(user_input)
        
        logging.info(f"【问答接口】发起对话结果: {json.dumps(post_result, ensure_ascii=False, indent=2)}")
        
        if not post_result["success"]:
            logging.error(f"【问答接口】发起对话失败: {post_result['error']}")
            return jsonify({"success": False, "error": post_result["error"]}), 500
        
        cid, chatid = post_result["data"]["conversation_id"], post_result["data"]["chat_id"]
        logging.info(f"【问答接口】会话信息 - conversation_id: {cid}, chat_id: {chatid}")

        # 2. 轮询结果（聚合所有片段，等待内容稳定后一次性返回）
        max_poll_times = 60
        poll_interval = 2
        last_len = 0
        stable_count = 0
        
        logging.info(f"【问答接口】开始轮询，最多 {max_poll_times} 次，间隔 {poll_interval} 秒")
        
        for poll_count in range(max_poll_times):
            time.sleep(poll_interval)
            logging.info(f"【问答接口】第 {poll_count + 1} 次轮询")
            
            get_result = coze_retrieve_chat(cid, chatid, COZE_AGENT_ID)
            logging.info(f"【问答接口】轮询结果: {json.dumps(get_result, ensure_ascii=False, indent=2)}")
            
            if get_result.get("success"):
                raw_data = get_result["data"]["raw_response"].get("data", [])
                full_text = extract_assistant_text(raw_data)
                cur_len = len(full_text)
                logging.info(f"【问答接口】聚合长度: {cur_len}, 上次长度: {last_len}, 稳定次数: {stable_count}")

                if cur_len > 0:
                    if cur_len == last_len:
                        stable_count += 1
                        logging.info(f"【问答接口】内容长度未变化，稳定次数: {stable_count}")
                    else:
                        stable_count = 0
                        logging.info(f"【问答接口】内容长度变化: {last_len} -> {cur_len}")
                    last_len = cur_len

                    if stable_count >= 2:
                        logging.info(f"【问答接口】内容稳定，返回结果，最终长度: {cur_len}")
                        return jsonify({
                            "success": True,
                            "data": {"reply": full_text.strip()}
                        })
                else:
                    logging.info("【问答接口】暂无内容，继续等待")

        logging.error("【问答接口】轮询超时")
        return jsonify({"success": False, "error": "轮询超时"}), 504

    except Exception as e:
        logging.error(f"【问答接口】异常: {str(e)}")
        return jsonify({"success": False, "error": str(e)}), 500

# -------------------------- 基础路由 --------------------------
@app.route('/health', methods=['GET'])
def health_check():
    return jsonify({"success": True, "port": os.getenv('PORT_COZE', 8005)})

@app.route('/coze/call-agent', methods=['POST'])
def api_post():
    data = request.get_json()
    
    logging.info(f"【基础对话】收到请求: {json.dumps(data, ensure_ascii=False, indent=2)}")
    
    if not data or not data.get("user_input"):
        logging.error("【基础对话】缺少user_input")
        return jsonify({"success": False, "error": "缺少user_input"}), 400
    
    result = coze_post_chat(data["user_input"], data.get("conversation_id"))
    logging.info(f"【基础对话】返回结果: {json.dumps(result, ensure_ascii=False, indent=2)}")
    return jsonify(result)

@app.route('/coze/retrieve-chat', methods=['GET'])
def api_get():
    cid = request.args.get("conversation_id")
    chatid = request.args.get("chat_id")
    
    logging.info(f"【轮询对话】收到请求 - conversation_id: {cid}, chat_id: {chatid}")
    
    if not cid or not chatid:
        logging.error("【轮询对话】缺少会话ID")
        return jsonify({"success": False, "error": "缺少会话ID"}), 400
    
    result = coze_retrieve_chat(cid, chatid, COZE_AGENT_ID)
    logging.info(f"【轮询对话】返回结果: {json.dumps(result, ensure_ascii=False, indent=2)}")
    return jsonify(result)

if __name__ == '__main__':
    port = int(os.getenv('PORT_COZE', 8005))
    debug = os.getenv('DEBUG', 'False').lower() == 'true'
    app.run(host='0.0.0.0', port=port, debug=debug)