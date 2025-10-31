#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
后端API服务 - 连接前端React应用和Dify智能体服务
基于Dify API接口实现
"""

from flask import Flask, request, jsonify, Response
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

log_file = os.path.join(log_dir, f"dify_api_server_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log")
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(log_file, encoding='utf-8'),
        logging.StreamHandler()
    ]
)

# 从环境变量加载Dify配置信息
DIFY_BASE_URL = os.getenv("DIFY_BASE_URL", "http://localhost/v1")
DIFY_API_KEY = os.getenv("DIFY_API_KEY", "app-5U5VJeHDE6IVfmXwoL09toPF")

# 打印当前使用的配置信息
logging.info(f"当前使用的DIFY_BASE_URL: {DIFY_BASE_URL}")
logging.info(f"当前使用的DIFY_API_KEY: {DIFY_API_KEY[:10]}...")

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

# 生成Dify认证头
def get_dify_headers():
    headers = {
        "Authorization": f"Bearer {DIFY_API_KEY}",
        "Content-Type": "application/json",
    }
    return headers

# 调用Dify智能体服务
def call_dify_agent(user_input, conversation_id=None, user_id=None, additional_params=None):
    """调用Dify智能体服务"""
    agent_url = f"{DIFY_BASE_URL}/chat-messages"
    
    headers = get_dify_headers()
    
    # 准备请求体
    payload = {
        "inputs": additional_params or {},
        "query": user_input,
        "response_mode": "streaming",  # Agent Chat App只支持streaming模式
        "user": user_id or str(uuid.uuid4()),
        "auto_generate_name": True
    }
    
    # 只有当conversation_id存在且不为空时才添加到请求中
    if conversation_id and conversation_id.strip():
        payload["conversation_id"] = conversation_id
    
    try:
        logging.info(f"调用Dify智能体 - 用户输入: {user_input}")
        logging.info(f"请求体: {json.dumps(payload, ensure_ascii=False)}")

        start_time = time.time()
        session = create_session()
        response = session.post(
            agent_url,
            headers=headers,
            json=payload,
            timeout=REQUEST_TIMEOUT,
            verify=True,
            stream=True  # 启用流式响应
        )

        if response.status_code != 200:
            # 如果状态码不是200，尝试解析错误信息
            try:
                error_data = response.json()
                error_message = f"HTTP错误: {response.status_code}, 响应: {error_data}"
                logging.error(f"调用Dify智能体失败: {error_message}")
                return {"success": False, "error": error_message}
            except:
                error_message = f"HTTP错误: {response.status_code}, 响应: {response.text}"
                logging.error(f"调用Dify智能体失败: {error_message}")
                return {"success": False, "error": error_message}

        # 处理streaming响应
        full_answer = ""
        conversation_id = None
        message_id = None

        for line in response.iter_lines():
            if line:
                line = line.decode('utf-8')
                if line.startswith('data: '):
                    data_str = line[6:]  # 去掉 'data: ' 前缀
                    if data_str.strip() == '[DONE]':
                        break
                    try:
                        data = json.loads(data_str)
                        event = data.get('event', '')

                        if event == 'message':
                            # 完整消息事件
                            full_answer = data.get('answer', '')
                            conversation_id = data.get('conversation_id')
                            message_id = data.get('message_id')
                        elif event == 'agent_message':
                            # Agent消息事件，累积答案
                            full_answer += data.get('answer', '')
                            conversation_id = data.get('conversation_id')
                            message_id = data.get('message_id')
                        elif event == 'message_end':
                            # 消息结束事件
                            conversation_id = data.get('conversation_id')
                            message_id = data.get('message_id')
                        elif event == 'error':
                            # 错误事件
                            error_msg = data.get('message', '未知错误')
                            logging.error(f"Dify智能体返回错误: {error_msg}")
                            return {"success": False, "error": error_msg}

                    except json.JSONDecodeError:
                        # 忽略无法解析的行
                        continue

        elapsed_time = time.time() - start_time
        logging.info(f"Dify智能体调用完成，耗时: {elapsed_time:.2f}秒")

        # 构造类似blocking模式的响应格式
        response_data = {
            "answer": full_answer,
            "conversation_id": conversation_id,
            "message_id": message_id
        }

        logging.info(f"Dify智能体响应: {json.dumps(response_data, ensure_ascii=False, indent=2)}")

        return {"success": True, "data": response_data}
            
    except requests.exceptions.Timeout:
        error_msg = f"调用Dify智能体超时 (>{REQUEST_TIMEOUT}秒)"
        logging.error(error_msg)
        return {"success": False, "error": error_msg}
    except Exception as e:
        error_msg = f"调用Dify智能体异常: {str(e)}"
        logging.error(f"{error_msg}\n{traceback.format_exc()}")
        return {"success": False, "error": error_msg}

# 从Dify响应中提取回复内容
def extract_dify_response(response_data):
    """从Dify响应中提取回复内容"""
    try:
        # Dify阻塞模式响应结构
        if response_data.get("answer"):
            return response_data["answer"]
        
        # 如果没有answer字段，尝试从其他字段提取
        if response_data.get("message"):
            return response_data["message"]
            
        # 返回原始响应
        return json.dumps(response_data, ensure_ascii=False)
        
    except Exception as e:
        error_msg = f"提取Dify响应数据异常: {str(e)}"
        logging.error(f"{error_msg}\n{traceback.format_exc()}")
        return "智能体响应解析失败"

# API路由

@app.route('/health', methods=['GET'])
def health_check():
    """健康检查"""
    return jsonify({
        "success": True,
        "message": "Dify API服务运行正常",
        "timestamp": datetime.now().isoformat(),
        "base_url": DIFY_BASE_URL
    })

@app.route('/call-agent', methods=['POST'])
def api_call_agent():
    """调用Dify智能体API"""
    try:
        data = request.get_json()
        
        if not data:
            return jsonify({
                "success": False,
                "error": "请求体不能为空"
            }), 400
        
        user_input = data.get('user_input', '').strip()
        session_id = data.get('session_id')
        additional_params = data.get('additional_params')
        
        if not user_input:
            return jsonify({
                "success": False,
                "error": "用户输入不能为空"
            }), 400
        
        # 生成用户ID（可以基于session_id）
        user_id = f"user_{session_id}" if session_id else str(uuid.uuid4())
        
        # 对于新会话，不传递conversation_id
        # 只有当明确知道conversation_id存在时才传递
        conversation_id = None
        if session_id and hasattr(request, 'conversation_cache'):
            conversation_id = getattr(request, 'conversation_cache', {}).get(session_id)
        
        # 调用Dify智能体
        result = call_dify_agent(user_input, conversation_id, user_id, additional_params)
        
        if result["success"]:
            # 提取响应内容
            response_content = extract_dify_response(result["data"])
            
            # 提取会话ID（如果有）
            returned_conversation_id = result["data"].get("conversation_id", session_id)
            
            return jsonify({
                "success": True,
                "data": response_content,
                "message": "调用成功",
                "session_id": session_id,
                "conversation_id": returned_conversation_id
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

@app.route('/call-agent-stream', methods=['POST'])
def api_call_agent_stream():
    """调用Dify智能体API - 流式模式"""
    try:
        data = request.get_json()
        
        if not data:
            return jsonify({
                "success": False,
                "error": "请求体不能为空"
            }), 400
        
        user_input = data.get('user_input', '').strip()
        session_id = data.get('session_id')
        additional_params = data.get('additional_params')
        
        if not user_input:
            return jsonify({
                "success": False,
                "error": "用户输入不能为空"
            }), 400
        
        def generate_stream():
            agent_url = f"{DIFY_BASE_URL}/chat-messages"
            headers = get_dify_headers()
            
            user_id = f"user_{session_id}" if session_id else str(uuid.uuid4())
            
            payload = {
                "inputs": additional_params or {},
                "query": user_input,
                "response_mode": "streaming",
                "user": user_id,
                "auto_generate_name": True
            }
            
            if session_id:
                payload["conversation_id"] = session_id
            
            try:
                session = create_session()
                response = session.post(
                    agent_url,
                    headers=headers,
                    json=payload,
                    timeout=REQUEST_TIMEOUT,
                    stream=True
                )
                
                for line in response.iter_lines():
                    if line:
                        line = line.decode('utf-8')
                        if line.startswith('data: '):
                            yield line + '\n\n'
                        
            except Exception as e:
                error_data = {
                    "event": "error",
                    "message": str(e)
                }
                yield f"data: {json.dumps(error_data)}\n\n"
        
        return Response(
            generate_stream(),
            mimetype='text/event-stream',
            headers={
                'Cache-Control': 'no-cache',
                'Connection': 'keep-alive',
                'Access-Control-Allow-Origin': '*',
            }
        )
        
    except Exception as e:
        error_msg = f"流式API调用异常: {str(e)}"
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
            "title": "功能介绍",
            "description": "了解智能助手的主要功能",
            "question": "你好，请介绍一下你的功能"
        },
        {
            "title": "使用帮助", 
            "description": "获取使用指南和帮助信息",
            "question": "如何使用这个智能助手？"
        },
        {
            "title": "问题咨询",
            "description": "咨询相关问题和获取建议", 
            "question": "我有一个问题需要咨询"
        },
        {
            "title": "技术支持",
            "description": "获取技术相关的支持和解答",
            "question": "需要技术支持帮助"
        }
    ]
    
    return jsonify({
        "success": True,
        "data": questions
    })

if __name__ == '__main__':
    port = int(os.getenv('PORT_dify', 8002))  # 使用不同端口避免冲突
    debug = os.getenv('DEBUG', 'False').lower() == 'true'
    
    logging.info(f"启动Dify API服务器，端口: {port}, 调试模式: {debug}")
    app.run(host='0.0.0.0', port=port, debug=debug)

