# main_sync.py
import asyncio
import json
import uuid
import re
import os
import queue
import threading
import time
from datetime import datetime
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, FileResponse, JSONResponse
import uvicorn
from typing import Dict

from database_sync import init_db, create_session, save_message, get_session_messages, save_weather_history, get_all_sessions, get_session_info, delete_session
from weather_agent_sync import search_weather_process, search_weather_streaming


# ============================================================
# 初始化数据目录（支持容器化环境）
# ============================================================

def init_directories():
    """初始化必要的目录结构"""
    dirs = ['data', 'screenshots']
    for dir_name in dirs:
        if not os.path.exists(dir_name):
            os.makedirs(dir_name)
            print(f"[INIT] 创建目录: {dir_name}")


# ============================================================
# 进程池管理 - 动态生成工作进程
# ============================================================

process_pool = None
thread_pool = None

def get_process_pool():
    global process_pool
    if process_pool is None:
        max_workers = max(8, os.cpu_count() * 2)
        process_pool = ProcessPoolExecutor(max_workers=max_workers)
        print(f"[MAIN] 进程池创建，max_workers={max_workers}")
    return process_pool

def get_thread_pool():
    global thread_pool
    if thread_pool is None:
        thread_pool = ThreadPoolExecutor(max_workers=8)
    return thread_pool


# ============================================================
# WebSocket 连接管理
# ============================================================

class ConnectionManager:
    def __init__(self):
        self.active_connections: Dict[str, WebSocket] = {}

    async def connect(self, websocket: WebSocket, session_id: str):
        await websocket.accept()
        self.active_connections[session_id] = websocket
        print(f"📡 WebSocket 连接: {session_id}")

    def disconnect(self, session_id: str):
        if session_id in self.active_connections:
            del self.active_connections[session_id]

    async def send(self, session_id: str, data: dict):
        if session_id in self.active_connections:
            try:
                await self.active_connections[session_id].send_json(data)
            except:
                self.disconnect(session_id)


manager = ConnectionManager()

# 初始化数据目录和数据库
init_directories()
init_db()

# ============================================================
# FastAPI 应用
# ============================================================

app = FastAPI(title="Computer Use Agent")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


@app.get("/", response_class=HTMLResponse)
async def root():
    with open("index.html", "r", encoding="utf-8") as f:
        return f.read()


@app.get("/health")
async def health_check():
    """健康检查端点，用于 Docker 健康检查"""
    return JSONResponse(content={"status": "healthy", "timestamp": datetime.now().isoformat()})


@app.post("/sessions")
async def create_session_endpoint():
    session_id = str(uuid.uuid4())
    create_session(session_id, datetime.now().isoformat())
    return {"id": session_id, "created_at": datetime.now().isoformat()}


@app.get("/sessions")
async def get_sessions():
    sessions = get_all_sessions()
    return {"sessions": [{"id": s["id"], "created_at": s["created_at"]} for s in sessions]}


@app.get("/sessions/{session_id}/info")
async def get_session_detail(session_id: str):
    session = get_session_info(session_id)
    if session:
        return {"id": session["id"], "created_at": session["created_at"]}
    return {"error": "会话不存在"}


@app.delete("/sessions/{session_id}")
async def delete_session_endpoint(session_id: str):
    try:
        delete_session(session_id)
        return {"success": True}
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.get("/sessions/{session_id}/messages")
async def get_messages(session_id: str):
    messages = get_session_messages(session_id)
    return {"messages": [{"role": m["role"], "content": m["content"], "timestamp": m["timestamp"]} for m in messages]}


@app.get("/screenshot/{filename}")
async def get_screenshot(filename: str):
    if not filename.startswith("weather_") or not filename.endswith(".png"):
        return {"error": "无效的文件名"}

    file_path = os.path.join(os.path.dirname(__file__), "screenshots", filename)
    if not os.path.exists(file_path):
        file_path = os.path.join(os.path.dirname(__file__), filename)

    if os.path.exists(file_path):
        return FileResponse(file_path, media_type="image/png")
    else:
        return {"error": "文件不存在"}


# ============================================================
# WebSocket 端点
# ============================================================

@app.websocket("/ws/{session_id}")
async def websocket_endpoint(websocket: WebSocket, session_id: str):
    print(f"[DEBUG] WebSocket 连接尝试: session_id={session_id}")
    try:
        await manager.connect(websocket, session_id)
        print(f"[DEBUG] WebSocket 连接成功: session_id={session_id}")
    except Exception as e:
        print(f"[ERROR] WebSocket 连接失败: {e}")
        return

    async def send_progress(message: str, step_type: str = "info"):
        await manager.send(session_id, {"type": "progress", "step_type": step_type, "content": message})

    try:
        while True:
            try:
                data = await websocket.receive_text()
            except Exception as e:
                print(f"[ERROR] 接收消息失败: {e}")
                break

            try:
                if isinstance(data, bytes):
                    data = data.decode('utf-8')
                user_message = json.loads(data).get("message", data)
            except:
                user_message = data

            print(f"[DEBUG] 用户消息: {user_message}")

            save_message(session_id, "user", user_message, datetime.now().isoformat())
            await manager.send(session_id, {"type": "user_message", "content": user_message})

            if "天气" in user_message or "weather" in user_message:
                city_match = re.search(r'([\u4e00-\u9fa5]+)天气', user_message)
                city = city_match.group(1) if city_match else "迪拜"

                await send_progress(f"🚀 启动浏览器并搜索 {city} 天气...")

                # 使用独立进程池处理，完全并行不阻塞
                asyncio.create_task(handle_weather_parallel(city, session_id, manager, websocket))

            else:
                answer = f"收到：{user_message}\n\n💡 试试输入「城市+天气」，如「迪拜天气」"
                save_message(session_id, "assistant", answer, datetime.now().isoformat())
                await manager.send(session_id, {"type": "answer", "content": answer})
                await manager.send(session_id, {"type": "done", "content": "任务完成"})

    except WebSocketDisconnect:
        manager.disconnect(session_id)


async def handle_weather_streaming(city: str, session_id: str, mgr: ConnectionManager, websocket: WebSocket):
    """流式处理天气查询结果，通过队列实时推送"""
    result_queue = queue.Queue()
    full_summary = ""
    screenshot_path = None
    message_count = 0

    def run_in_thread():
        """在线程中运行流式天气搜索"""
        try:
            print(f"[THREAD {threading.get_ident()}] Starting search_weather_streaming for city={city}, session_id={session_id}")
            search_weather_streaming(city, session_id, result_queue)
            print(f"[THREAD {threading.get_ident()}] search_weather_streaming completed for city={city}, session_id={session_id}")
        except Exception as e:
            print(f"[THREAD {threading.get_ident()} ERROR] Exception in run_in_thread: {e}")
            import traceback
            traceback.print_exc()
            result_queue.put({"type": "error", "content": f"{type(e).__name__}: {str(e)}"})

    # 在线程池中启动任务
    thread_pool = get_thread_pool()
    future = thread_pool.submit(run_in_thread)
    print(f"[MAIN] Thread submitted for city={city}, session_id={session_id}")

    try:
        max_wait_time = 120
        wait_start = time.time()
        while True:
            # 检查超时
            if time.time() - wait_start > max_wait_time:
                print(f"[MAIN] Timeout for city={city}, session_id={session_id}")
                await mgr.send(session_id, {"type": "error", "content": "任务超时"})
                break

            try:
                # 非阻塞方式获取队列内容
                try:
                    item = result_queue.get(timeout=0.1)
                    message_count += 1
                    print(f"[MAIN] Received message #{message_count}: type={item.get('type')}, city={city}, session_id={session_id}")
                except queue.Empty:
                    # 检查 WebSocket 是否仍然连接
                    if session_id not in manager.active_connections:
                        print(f"[MAIN] Session disconnected for city={city}, session_id={session_id}")
                        break
                    continue

                msg_type = item.get("type")
                print(f"[MAIN] Processing message type: {msg_type} for city={city}, session_id={session_id}")

                if msg_type == "progress":
                    await mgr.send(session_id, {"type": "progress", "content": item["content"]})
                    print(f"[MAIN] Sent progress message for city={city}, session_id={session_id}")

                elif msg_type == "screenshot":
                    screenshot_path = item["content"]
                    screenshot_name = os.path.basename(screenshot_path)
                    print(f"[MAIN] Screenshot received: {screenshot_name} for city={city}, session_id={session_id}")
                    await mgr.send(session_id, {"type": "screenshot", "content": screenshot_name})
                    print(f"[MAIN] Sent screenshot message for city={city}, session_id={session_id}")

                elif msg_type == "stream":
                    token = item["content"]
                    full_summary += token
                    # 实时发送每个 token
                    await mgr.send(session_id, {"type": "stream", "content": token})

                elif msg_type == "done":
                    content = item.get("content", "")
                    success = item.get("success", False)
                    print(f"[MAIN] Done received: success={success}, content_len={len(content)} for city={city}, session_id={session_id}")
                    if success:
                        screenshot_name = os.path.basename(screenshot_path) if screenshot_path else ""
                        answer = f"✅ {city}天气：\n\n{content}"
                        save_message(session_id, "assistant", answer, datetime.now().isoformat())
                        if screenshot_path:
                            save_weather_history(session_id, city, "", content, screenshot_path, datetime.now().isoformat())
                        await mgr.send(session_id, {"type": "answer", "content": answer})
                    print(f"[MAIN] Done processing for city={city}, session_id={session_id}, total_messages={message_count}")
                    break

                elif msg_type == "error":
                    error_msg = item.get("content", "未知错误")
                    print(f"[MAIN] Error received: {error_msg} for city={city}, session_id={session_id}")
                    await mgr.send(session_id, {"type": "progress", "content": f"❌ 查询失败: {error_msg}"})
                    await mgr.send(session_id, {"type": "answer", "content": f"❌ 查询失败: {error_msg}"})
                    save_message(session_id, "assistant", f"查询失败: {error_msg}", datetime.now().isoformat())
                    break

            except Exception as e:
                print(f"[ERROR] 流式处理异常: {e}, city={city}, session_id={session_id}")
                import traceback
                traceback.print_exc()
                break

        print(f"[MAIN] Exiting loop for city={city}, session_id={session_id}, total_messages={message_count}")
        await mgr.send(session_id, {"type": "done", "content": "任务完成"})

    except Exception as e:
        print(f"[ERROR] 流式处理失败: {e}, city={city}, session_id={session_id}")
        import traceback
        traceback.print_exc()
        await mgr.send(session_id, {"type": "done", "content": "任务完成"})


async def handle_weather_parallel(city: str, session_id: str, mgr: ConnectionManager, websocket: WebSocket):
    """使用独立进程池并行处理天气查询，不阻塞其他会话"""
    print(f"[PARALLEL] 开始处理: city={city}, session_id={session_id}")
    try:
        # 提交到进程池，每个任务独立进程，完全隔离
        process_pool = get_process_pool()
        print(f"[PARALLEL] 进程池状态: {process_pool._max_workers} workers")
        future = process_pool.submit(search_weather_process, city, session_id)
        print(f"[PARALLEL] 任务已提交到进程池: city={city}, session_id={session_id}, future={future}")

        # 等待任务完成（不阻塞其他协程）
        result = await asyncio.wrap_future(future)
        print(f"[PARALLEL] 任务完成: city={city}, success={result.get('success')}")

        if result.get("success"):
            screenshot_name = os.path.basename(result['screenshot'])
            # 模拟流式输出，逐字显示
            full_answer = f"✅ {city}天气：\n\n{result['summary']}"

            # 先显示截图
            await mgr.send(session_id, {"type": "screenshot", "content": screenshot_name})

            # 发送初始AI消息
            streaming_msg_id = f"stream_{int(time.time()*1000)}"
            await mgr.send(session_id, {"type": "stream_start", "content": streaming_msg_id})

            # 模拟流式输出效果
            for i, char in enumerate(full_answer):
                await mgr.send(session_id, {"type": "stream", "content": char})
                if i % 5 == 0:  # 每5个字符休息一下，让UI有更新机会
                    await asyncio.sleep(0.01)

            await mgr.send(session_id, {"type": "stream_end", "content": streaming_msg_id})

            save_message(session_id, "assistant", full_answer, datetime.now().isoformat())
            save_weather_history(session_id, city, "", result['summary'], result['screenshot'],
                                 datetime.now().isoformat())
        else:
            error_msg = result.get("error", "未知错误")
            await mgr.send(session_id, {"type": "progress", "content": f"❌ 查询失败: {error_msg}"})
            save_message(session_id, "assistant", f"查询失败: {error_msg}", datetime.now().isoformat())
            await mgr.send(session_id, {"type": "answer", "content": f"❌ 查询失败: {error_msg}"})

        await mgr.send(session_id, {"type": "done", "content": "任务完成"})

    except Exception as e:
        print(f"[PARALLEL ERROR] 处理异常: {e}")
        import traceback
        traceback.print_exc()
        await mgr.send(session_id, {"type": "done", "content": "任务完成"})


async def handle_weather_result(future, city: str, session_id: str, mgr: ConnectionManager, websocket: WebSocket):
    """异步处理天气查询结果（非流式版本）"""
    try:
        result = await asyncio.wrap_future(future)
        print(f"[MAIN] 任务完成: city={city}, success={result.get('success')}")

        if result.get("success"):
            screenshot_name = os.path.basename(result['screenshot'])
            answer = f"✅ {city}天气：\n\n{result['summary']}\n\n📸 截图: {screenshot_name}"
            save_message(session_id, "assistant", answer, datetime.now().isoformat())
            await mgr.send(session_id, {"type": "answer", "content": answer})
            save_weather_history(session_id, city, "", result['summary'], result['screenshot'],
                                 datetime.now().isoformat())
        else:
            error_msg = result.get("error", "未知错误")
            await mgr.send(session_id, {"type": "progress", "content": f"❌ 查询失败: {error_msg}"})
            save_message(session_id, "assistant", f"查询失败: {error_msg}", datetime.now().isoformat())
            await mgr.send(session_id, {"type": "answer", "content": f"❌ 查询失败: {error_msg}"})

        await mgr.send(session_id, {"type": "done", "content": "任务完成"})

    except Exception as e:
        print(f"[ERROR] 处理结果异常: {e}")
        await mgr.send(session_id, {"type": "done", "content": "任务完成"})


if __name__ == "__main__":
    print(f"[MAIN] 启动服务器，进程池 max_workers={os.cpu_count() * 2}")
    uvicorn.run("main_sync:app", host="0.0.0.0", port=8010, reload=False)
