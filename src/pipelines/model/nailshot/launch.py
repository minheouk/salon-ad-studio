"""서버 켜기 도우미: 빈 포트 찾기 · 서버가 뜨면 브라우저 열기. 서버는 항상 127.0.0.1(이 PC)에서만 열어요."""
import socket
import threading
import time
import webbrowser

HOST = "127.0.0.1"      # 팀 규칙: 포트는 외부에 열지 않아요. 다른 기기에서는 SSH 포트 포워딩


def free_port(port, tries=20):
    """port 가 이미 쓰이고 있으면 다음 번호를 찾아요 (--port 를 직접 준 경우에는 쓰지 않아요)."""
    for p in range(port, port + tries):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sk:
            try:
                sk.bind((HOST, p))
            except OSError:
                continue
        if p != port:
            print(f"(알림) 포트 {port} 는 다른 프로그램이 쓰고 있어서 {p} 로 켤게요.")
        return p
    return port


def open_browser_when_ready(port):
    """서버가 응답하기 시작하면 웹 화면을 브라우저로 열어요 (최대 약 60초 기다림)."""
    def wait_and_open():
        for _ in range(120):
            try:
                with socket.create_connection((HOST, port), timeout=0.5):
                    break
            except OSError:
                time.sleep(0.5)
        webbrowser.open(f"http://localhost:{port}")
    threading.Thread(target=wait_and_open, daemon=True).start()
