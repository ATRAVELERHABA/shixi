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
CORS(app)  # 允许跨域请求，适配前端调用

# -------------------------- 日志配置--------------------------
log_dir = "fastgpt_logs"
if not os.path.exists(log_dir):
    os.makedirs(log_dir)

# 日志文件按时间命名，同时输出到控制台和文件
log_file = os.path.join(log_dir, f"fastgpt_api_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log")
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(module)s:%(lineno)d - %(message)s',
    handlers=[
        logging.FileHandler(log_file, encoding='utf-8'),
        logging.StreamHandler()
    ]
)

# 从.env读取FastGPT配置，提供默认值避免启动失败
FASTGPT_BASE_URL = os.getenv("FASTGPT_BASE_URL", "http://121.43.152.9:3000")  # 本地部署默认地址
FASTGPT_API_KEY = os.getenv("FASTGPT_API_KEY", "fastgpt-xSkdgf8MLR7LjyVfrZxvm9dI9UmXHUOge77Yx8JPzV2i8ofReV2EvDHO9wvhzQqj1")  # 必传，从FastGPT应用页获取
FASTGPT_APP_ID = os.getenv("FASTGPT_APP_ID", "68d4a29cdc9d7b33d00c016f")     # 部分FastGPT版本需此参数
PORT = int(os.getenv("FASTGPT_PORT", 8004))          # 后端服务端口
DEBUG = os.getenv("DEBUG", "False").lower() == "true"
REQUEST_TIMEOUT = 600  # 超时时间

# 打印配置信息，方便排查环境问题
logging.info(f"===== FastGPT配置信息 =====")
logging.info(f"FASTGPT_BASE_URL: {FASTGPT_BASE_URL}")
logging.info(f"FASTGPT_APP_ID: {FASTGPT_APP_ID or '未配置（部分版本可省略）'}")
logging.info(f"服务端口: {PORT}, 调试模式: {DEBUG}")
logging.info(f"===========================")

# 禁用代理
os.environ['HTTP_PROXY'] = ''
os.environ['HTTPS_PROXY'] = ''
os.environ['http_proxy'] = ''
os.environ['https_proxy'] = ''

# -------------------------- 网络会话配置--------------------------
def create_session():
    """创建禁用代理、带重试机制的会话，确保请求稳定性"""
    session = requests.Session()
    session.trust_env = False  # 禁用系统代理
    session.proxies = {'http': None, 'https': None}
    
    # 重试策略：针对5xx错误和429限流，最多重试3次
    retry_strategy = Retry(
        total=3,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["POST"],
        backoff_factor=1  # 重试间隔：1s, 2s, 4s...
    )
    
    adapter = HTTPAdapter(max_retries=retry_strategy)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    
    return session

# -------------------------- FastGPT鉴权与请求构造--------------------------
def get_fastgpt_auth_headers():
    """生成FastGPT所需的鉴权头（Bearer Token模式，替换原HMAC签名）"""
    headers = {
        "Authorization": f"Bearer {FASTGPT_API_KEY}",
        "Content-Type": "application/json",
        "X-App-Id": FASTGPT_APP_ID  # 可选参数，部分FastGPT版本需要
    }
    # 过滤空值头，避免无效参数
    return {k: v for k, v in headers.items() if v}

def call_fastgpt_chat(user_input, session_id, stream=False, additional_params=None):
    """
    核心：调用FastGPT对话接口
    参数：
        user_input: 用户输入内容
        session_id: 对话唯一ID（对应FastGPT的chatId）
        stream: 是否流式返回
        additional_params: 额外参数（如variables、detail）
    返回：成功字典（含data）或失败字典（含error）
    """
    # 1. 构造FastGPT接口地址
    fastgpt_chat_url = f"{FASTGPT_BASE_URL}/api/v1/chat/completions"
    
    # 2. 准备请求头
    headers = get_fastgpt_auth_headers()
    logging.info(f"请求头: {json.dumps(headers, ensure_ascii=False)}")
    
    # 3. 构造请求体
    payload = {
        "chatId": session_id,          # 对话唯一ID，用于上下文管理
        "stream": stream,              # 流式/非流式开关
        "detail": additional_params.get("detail", False) if additional_params else False,  # 是否返回中间数据
        "messages": [{"role": "user", "content": user_input}]  # 用户输入
    }
    
    # 4. 合并额外参数
    if additional_params and "variables" in additional_params:
        payload["variables"] = additional_params["variables"]
        # 插件调用无需messages，删除避免参数冲突
        if payload["variables"]:
            payload.pop("messages")
    
    # 5. 发起请求
    try:
        logging.info(f"调用FastGPT - 用户输入: {user_input[:50]}...")  # 截断长输入，避免日志冗余
        logging.info(f"请求体: {json.dumps(payload, ensure_ascii=False)}")
        
        start_time = time.time()
        session = create_session()
        
        # 区分流式/非流式请求（流式需开启stream=True）
        if stream:
            response = session.post(
                fastgpt_chat_url,
                headers=headers,
                json=payload,
                timeout=REQUEST_TIMEOUT,
                verify=True,
                stream=True  # 流式响应关键参数
            )
        else:
            response = session.post(
                fastgpt_chat_url,
                headers=headers,
                json=payload,
                timeout=REQUEST_TIMEOUT,
                verify=True
            )
        
        elapsed_time = time.time() - start_time
        logging.info(f"FastGPT调用耗时: {elapsed_time:.2f}秒，状态码: {response.status_code}")
        
        # 6. 处理响应
        if response.status_code == 200:
            return {
                "success": True,
                "data": response  # 流式返回响应对象，非流式返回JSON
            }
        else:
            # 解析错误响应
            error_data = response.json() if response.text else {}
            error_msg = f"FastGPT返回错误: 状态码{response.status_code}，消息{error_data.get('message', '未知错误')}"
            logging.error(error_msg)
            return {"success": False, "error": error_msg}
            
    except requests.exceptions.Timeout:
        error_msg = f"FastGPT调用超时（>{REQUEST_TIMEOUT}秒）"
        logging.error(error_msg)
        return {"success": False, "error": error_msg}
    except Exception as e:
        error_msg = f"FastGPT调用异常: {str(e)}"
        logging.error(f"{error_msg}\n{traceback.format_exc()}")
        return {"success": False, "error": error_msg}

# -------------------------- 响应解析（适配FastGPT的返回格式）--------------------------
def extract_fastgpt_response(fastgpt_result, stream=False):
    """
    提取FastGPT的有效响应内容
    参数：
        fastgpt_result: call_fastgpt_chat的返回结果
        stream: 是否为流式响应
    返回：提取后的回答内容
    """
    if not fastgpt_result["success"]:
        return None, fastgpt_result["error"]
    
    response = fastgpt_result["data"]
    try:
        # 1. 处理非流式响应
        if not stream:
            response_data = response.json()
            # FastGPT非流式响应格式：choices[0].message.content
            if response_data.get("choices") and len(response_data["choices"]) > 0:
                return response_data["choices"][0]["message"]["content"], None
            else:
                return None, f"FastGPT响应格式异常: {json.dumps(response_data, ensure_ascii=False)}"
        
        # 2. 处理流式响应
        def stream_generator():
            for chunk in response.iter_lines(chunk_size=1024):
                if chunk:
                    # FastGPT流式响应格式：data: {JSON}
                    chunk_str = chunk.decode("utf-8").strip()
                    if chunk_str.startswith("data: "):
                        yield chunk_str + "\n\n"  # 符合SSE规范
        return stream_generator(), None
    
    except Exception as e:
        error_msg = f"解析FastGPT响应异常: {str(e)}"
        logging.error(f"{error_msg}\n{traceback.format_exc()}")
        return None, error_msg

# -------------------------- 路由设计--------------------------
@app.route('/health', methods=['GET'])
def health_check():
    """健康检查接口（复用原代码逻辑，补充FastGPT配置检查）"""
    # 检查关键配置是否缺失
    config_ok = all([FASTGPT_BASE_URL, FASTGPT_API_KEY])
    status = "正常" if config_ok else "异常（缺少关键配置）"
    
    return jsonify({
        "success": config_ok,
        "message": f"FastGPT API服务运行{status}",
        "timestamp": datetime.now().isoformat(),
        "fastgpt_config": {
            "base_url": FASTGPT_BASE_URL,
            "app_id": FASTGPT_APP_ID or "未配置"
        }
    })

@app.route('/api/fastgpt/chat', methods=['POST'])
def api_fastgpt_chat():
    """核心接口：调用FastGPT对话（支持流式/非流式、插件调用）"""
    try:
        # 1. 接收前端参数
        data = request.get_json()
        if not data:
            return jsonify({
                "success": False,
                "error": "请求体不能为空（需为JSON格式）"
            }), 400
        
        # 2. 提取并校验参数
        user_input = data.get('user_input', '').strip()
        session_id = data.get('session_id')  # 对应FastGPT的chatId
        stream = data.get('stream', False)   # 是否流式返回
        additional_params = data.get('additional_params', {})  # 额外参数（如detail、variables）
        
        # 校验用户输入
        if not user_input:
            return jsonify({
                "success": False,
                "error": "用户输入不能为空"
            }), 400
        
        # 生成/校验session_id
        if not session_id:
            session_id = str(uuid.uuid4())
            logging.info(f"未传入session_id，自动生成: {session_id}")
        else:
            try:
                uuid.UUID(session_id)
            except ValueError:
                session_id = str(uuid.uuid4())
                logging.warning(f"session_id格式无效（{session_id}），自动生成新ID: {session_id}")
        
        # 3. 调用FastGPT
        fastgpt_result = call_fastgpt_chat(
            user_input=user_input,
            session_id=session_id,
            stream=stream,
            additional_params=additional_params
        )
        
        # 4. 处理响应（区分流式/非流式）
        if not fastgpt_result["success"]:
            return jsonify({
                "success": False,
                "error": fastgpt_result["error"],
                "session_id": session_id
            }), 500
        
        # 提取响应内容
        response_content, extract_error = extract_fastgpt_response(fastgpt_result, stream)
        if extract_error:
            return jsonify({
                "success": False,
                "error": extract_error,
                "session_id": session_id
            }), 500
        
        # 流式响应：返回Response对象
        if stream:
            return Response(
                response_content,
                mimetype="text/event-stream",
                headers={
                    "Cache-Control": "no-cache",
                    "Connection": "keep-alive",
                    "session-id": session_id  # 自定义头传递session_id
                }
            )
        
        # 非流式响应：返回JSON
        return jsonify({
            "success": True,
            "data": response_content,
            "message": "FastGPT调用成功",
            "session_id": session_id,
            "timestamp": datetime.now().isoformat()
        })
    
    except Exception as e:
        error_msg = f"API接口异常: {str(e)}"
        logging.error(f"{error_msg}\n{traceback.format_exc()}")
        return jsonify({
            "success": False,
            "error": error_msg
        }), 500

@app.route('/quick-questions', methods=['GET'])
def get_quick_questions():
    """快速问题建议接口（替换为FastGPT相关示例）"""
    questions = [
        {
            "title": "FastGPT基础调用",
            "description": "测试FastGPT普通对话功能",
            "question": "如何用Python调用FastGPT的对话接口？"
        },
        {
            "title": "插件调用示例",
            "description": "测试FastGPT插件功能（需提前配置插件）",
            "question": "调用天气插件，查询北京今天的天气"
        },
        {
            "title": "上下文对话",
            "description": "测试FastGPT的对话上下文管理",
            "question": "我刚才问的问题是什么？请复述并回答"
        },
        {
            "title": "文件分析",
            "description": "测试FastGPT解析文件内容的能力",
            "question": "帮我分析这个文件里的关键信息：https://example.com/test.pdf"
        }
    ]
    
    return jsonify({
        "success": True,
        "data": questions,
        "message": "FastGPT快速测试问题列表"
    })

# -------------------------- 服务启动--------------------------
if __name__ == '__main__':
    logging.info(f"===== FastGPT API服务启动 =====")
    app.run(host='0.0.0.0', port=PORT, debug=DEBUG, threaded=True)
    logging.info(f"FastGPT API服务已停止")