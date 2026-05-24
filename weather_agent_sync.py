# weather_agent_sync.py
import os
import sys
import time
import threading
import queue
from datetime import datetime
from playwright.sync_api import sync_playwright
from openai import OpenAI
from dotenv import load_dotenv

# 加载环境变量
load_dotenv()


def search_weather_streaming(city: str, session_id: str, result_queue: queue.Queue):
    """流式版本：通过队列逐块返回结果"""
    start_time = time.time()
    print(f"[PROCESS {os.getpid()}] Starting STREAMING weather search: city={city}, session_id={session_id}")

    try:
        print(f"[PROCESS {os.getpid()}] Step 1: Launching browser...")
        t0 = time.time()
        with sync_playwright() as p:
            print(f"[PROCESS {os.getpid()}] Step 2: Browser launched in {time.time()-t0:.2f}s")
            t1 = time.time()

            is_docker = os.environ.get('DOCKER_ENV', 'false').lower() == 'true'
            browser_path = None
            if os.name == 'nt':
                browser_path = "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"

            launch_args = [
                '--disable-blink-features=AutomationControlled',
                '--disable-gpu',
                '--disable-dev-shm-usage',
                '--no-sandbox',
                '--disable-setuid-sandbox',
            ]
            if not is_docker and os.name == 'nt':
                launch_args.append(f'--window-title={city}')

            browser = p.chromium.launch(
                executable_path=browser_path,
                headless=is_docker,
                args=launch_args
            )

            context = browser.new_context(
                viewport={'width': 1366, 'height': 768},
                user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
            )

            page = context.new_page()
            print(f"[PROCESS {os.getpid()}] Step 3: Context & page created in {time.time()-t1:.2f}s")

            t2 = time.time()
            page.goto(f'https://www.bing.com/search?q={city}+weather+today',
                      wait_until='domcontentloaded', timeout=30000)
            print(f"[PROCESS {os.getpid()}] Step 4: Page loaded in {time.time()-t2:.2f}s")

            t3 = time.time()
            page.wait_for_timeout(2000)
            print(f"[PROCESS {os.getpid()}] Step 5: Waited {time.time()-t3:.2f}s")

            screenshot_dir = 'screenshots'
            if not os.path.exists(screenshot_dir):
                os.makedirs(screenshot_dir)

            screenshot_path = f"{screenshot_dir}/weather_{city}_{session_id[:8]}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
            page.screenshot(path=screenshot_path)
            print(f"[PROCESS {os.getpid()}] Step 6: Screenshot saved")

            t4 = time.time()
            page_content = page.evaluate('''
                () => {
                    let text = '';
                    const bodies = document.querySelectorAll('.b_paractl, .b_vListAddExp, .b_ansruns, .b_caption');
                    bodies.forEach(b => { if (b.innerText) text += b.innerText + '\\n'; });
                    if (!text || text.length < 50) text = document.body.innerText;
                    return text.substring(0, 5000);
                }
            ''')
            print(f"[PROCESS {os.getpid()}] Step 7: Content extracted ({len(page_content)} chars) in {time.time()-t4:.2f}s")

            browser.close()

            # 发送截图路径
            result_queue.put({"type": "screenshot", "content": screenshot_path})

            t5 = time.time()
            api_key = os.environ.get('OPENAI_API_KEY', '')

            client = OpenAI(
                api_key=api_key,
                base_url="https://dashscope.aliyuncs.com/compatible-mode/v1"
            )

            # 发送开始消息
            result_queue.put({"type": "progress", "content": "🤖 AI 正在分析天气信息..."})

            # 使用流式 API 调用
            print(f"[PROCESS {os.getpid()}] Step 8: Starting STREAMING API call...")
            stream = client.chat.completions.create(
                model="qwen3-vl-32b-thinking",
                messages=[
                    {"role": "system", "content": "你是天气助手，从网页内容中提取天气信息，用简洁的中文总结。"},
                    {"role": "user",
                     "content": f"提取并总结以下内容中的{city}天气信息（温度、天气状况、湿度、风力）：\n\n{page_content[:3000]}"}
                ],
                max_tokens=500,
                stream=True  # 启用流式传输
            )

            full_content = ""
            for chunk in stream:
                if chunk.choices and chunk.choices[0].delta.content:
                    token = chunk.choices[0].delta.content
                    full_content += token
                    # 发送每个 token 块
                    result_queue.put({"type": "stream", "content": token})
                    print(f"[PROCESS {os.getpid()}] Stream token: {token[:20]}...")

            print(f"[PROCESS {os.getpid()}] Step 9: API streaming completed in {time.time()-t5:.2f}s")

            # 发送完成消息
            result_queue.put({"type": "done", "content": full_content, "success": True})
            print(f"[PROCESS {os.getpid()}] Total time: {time.time()-start_time:.2f}s")

    except Exception as e:
        result_queue.put({"type": "error", "content": f"{type(e).__name__}: {str(e)}"})
        print(f"[PROCESS {os.getpid()}] Error after {time.time()-start_time:.2f}s: {e}")


def search_weather_process(city: str, session_id: str):
    """独立进程版本，供 ProcessPoolExecutor 调用（非流式版本）"""
    result = {
        "success": False,
        "summary": "",
        "screenshot": None,
        "error": None
    }
    start_time = time.time()
    print(f"[PROCESS {os.getpid()}] Starting weather search: city={city}, session_id={session_id}")

    try:
        print(f"[PROCESS {os.getpid()}] Step 1: Launching browser...")
        t0 = time.time()
        with sync_playwright() as p:
            print(f"[PROCESS {os.getpid()}] Step 2: Browser launched in {time.time()-t0:.2f}s")
            t1 = time.time()

            is_docker = os.environ.get('DOCKER_ENV', 'false').lower() == 'true'

            browser_path = None
            if os.name == 'nt':
                browser_path = "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"
            elif is_docker:
                pass

            launch_args = [
                '--disable-blink-features=AutomationControlled',
                '--disable-gpu',
                '--disable-dev-shm-usage',
                '--no-sandbox',
                '--disable-setuid-sandbox',
            ]

            if not is_docker and os.name == 'nt':
                launch_args.append(f'--window-title={city}')

            browser = p.chromium.launch(
                executable_path=browser_path,
                headless=is_docker,
                args=launch_args
            )

            context = browser.new_context(
                viewport={'width': 1366, 'height': 768},
                user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
            )

            page = context.new_page()
            print(f"[PROCESS {os.getpid()}] Step 3: Context & page created in {time.time()-t1:.2f}s")

            t2 = time.time()
            page.goto(f'https://www.bing.com/search?q={city}+weather+today',
                      wait_until='domcontentloaded', timeout=30000)
            print(f"[PROCESS {os.getpid()}] Step 4: Page loaded in {time.time()-t2:.2f}s")

            t3 = time.time()
            page.wait_for_timeout(2000)
            print(f"[PROCESS {os.getpid()}] Step 5: Waited {time.time()-t3:.2f}s")

            screenshot_dir = 'screenshots'
            if not os.path.exists(screenshot_dir):
                os.makedirs(screenshot_dir)

            screenshot_path = f"{screenshot_dir}/weather_{city}_{session_id[:8]}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
            page.screenshot(path=screenshot_path)
            result["screenshot"] = screenshot_path
            print(f"[PROCESS {os.getpid()}] Step 6: Screenshot saved")

            t4 = time.time()
            page_content = page.evaluate('''
                () => {
                    let text = '';
                    const bodies = document.querySelectorAll('.b_paractl, .b_vListAddExp, .b_ansruns, .b_caption');
                    bodies.forEach(b => { if (b.innerText) text += b.innerText + '\\n'; });
                    if (!text || text.length < 50) text = document.body.innerText;
                    return text.substring(0, 5000);
                }
            ''')
            print(f"[PROCESS {os.getpid()}] Step 7: Content extracted ({len(page_content)} chars) in {time.time()-t4:.2f}s")

            browser.close()

            t5 = time.time()
            api_key = os.environ.get('OPENAI_API_KEY', '')
            client = OpenAI(
                api_key=api_key,
                base_url="https://dashscope.aliyuncs.com/compatible-mode/v1"
            )

            completion = client.chat.completions.create(
                model="qwen3-vl-32b-thinking",
                messages=[
                    {"role": "system", "content": "你是天气助手，从网页内容中提取天气信息，用简洁的中文总结。"},
                    {"role": "user",
                     "content": f"提取并总结以下内容中的{city}天气信息（温度、天气状况、湿度、风力）：\n\n{page_content[:3000]}"}
                ],
                max_tokens=500
            )
            print(f"[PROCESS {os.getpid()}] Step 8: API called in {time.time()-t5:.2f}s")

            result["summary"] = completion.choices[0].message.content
            result["success"] = True
            print(f"[PROCESS {os.getpid()}] Total time: {time.time()-start_time:.2f}s")

    except Exception as e:
        result["error"] = f"{type(e).__name__}: {str(e)}"
        print(f"[PROCESS {os.getpid()}] Error after {time.time()-start_time:.2f}s: {e}")

    return result


def search_weather_and_summary_sync(city: str, session_id: str, progress_callback=None):
    """同步版本，每个会话独立运行"""
    result = {
        "success": False,
        "summary": "",
        "screenshot": None,
        "error": None
    }
    print(f"[DEBUG] Entering search_weather_and_summary_sync: city={city}, session_id={session_id}")

    try:
        print(f"[DEBUG] Step 1: Starting Playwright...")
        with sync_playwright() as p:
            print(f"[DEBUG] Step 2: Launching browser...")

            is_docker = os.environ.get('DOCKER_ENV', 'false').lower() == 'true'
            browser_path = None

            if os.name == 'nt':
                browser_path = "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"

            launch_args = [
                '--disable-blink-features=AutomationControlled',
                '--disable-gpu',
                '--disable-dev-shm-usage',
                '--no-sandbox',
                '--disable-setuid-sandbox',
            ]

            if not is_docker and os.name == 'nt':
                launch_args.append(f'--window-title={city}')

            browser = p.chromium.launch(
                executable_path=browser_path,
                headless=is_docker,
                args=launch_args
            )
            print(f"[DEBUG] Step 3: Browser launched successfully")

            context = browser.new_context(
                viewport={'width': 1366, 'height': 768},
                user_agent='Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
            )
            print(f"[DEBUG] Step 4: Context created")

            page = context.new_page()
            print(f"[DEBUG] Step 5: Page created")

            if progress_callback:
                progress_callback(f"🔍 正在搜索 {city} 天气...", "search")

            print(f"[DEBUG] Step 6: Navigating to Bing search...")
            page.goto(f'https://www.bing.com/search?q={city}+weather+today',
                      wait_until='domcontentloaded')
            print(f"[DEBUG] Step 7: Page loaded")

            page.wait_for_timeout(3000)
            print(f"[DEBUG] Step 8: Waited 3 seconds")

            screenshot_dir = 'screenshots'
            if not os.path.exists(screenshot_dir):
                os.makedirs(screenshot_dir)

            screenshot_path = f"{screenshot_dir}/weather_{city}_{session_id[:8]}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
            page.screenshot(path=screenshot_path)
            result["screenshot"] = screenshot_path
            print(f"[DEBUG] Step 9: Screenshot saved: {screenshot_path}")

            print(f"[DEBUG] Step 10: Extracting page content...")
            page_content = page.evaluate('''
                () => {
                    let text = '';
                    const bodies = document.querySelectorAll('.b_paractl, .b_vListAddExp, .b_ansruns, .b_caption');
                    bodies.forEach(b => { if (b.innerText) text += b.innerText + '\\n'; });
                    if (!text || text.length < 50) text = document.body.innerText;
                    return text.substring(0, 5000);
                }
            ''')
            print(f"[DEBUG] Step 11: Page content extracted, length={len(page_content)}")

            browser.close()
            print(f"[DEBUG] Step 12: Browser closed")

            print(f"[DEBUG] Step 13: Calling OpenAI API...")
            api_key = os.environ.get('OPENAI_API_KEY', '')

            client = OpenAI(
                api_key=api_key,
                base_url="https://dashscope.aliyuncs.com/compatible-mode/v1"
            )

            completion = client.chat.completions.create(
                model="qwen3-vl-32b-thinking",
                messages=[
                    {"role": "system", "content": "你是天气助手，从网页内容中提取天气信息，用简洁的中文总结。"},
                    {"role": "user",
                     "content": f"提取并总结以下内容中的{city}天气信息（温度、天气状况、湿度、风力）：\n\n{page_content[:3000]}"}
                ],
                max_tokens=500
            )
            print(f"[DEBUG] Step 14: API call successful")

            result["summary"] = completion.choices[0].message.content
            result["success"] = True
            print(f"[DEBUG] Step 15: Result successful, summary length={len(result['summary'])}")

    except Exception as e:
        print(f"[ERROR] Exception caught: {type(e).__name__}: {str(e)}")
        import traceback
        print(f"[ERROR] Traceback: {traceback.format_exc()}")
        result["error"] = f"{type(e).__name__}: {str(e)}"

    print(f"[DEBUG] Exiting search_weather_and_summary_sync: success={result['success']}, error={result['error']}")
    return result