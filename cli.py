"""
PPT Agent CLI 客户端
支持命令模式和交互模式

用法：
  python cli.py                    # 交互模式
  python cli.py generate "主题"     # 命令模式
  python cli.py status <id>
  python cli.py list
  python cli.py confirm <id>
  python cli.py revise <id> "反馈"
  python cli.py export <id>
"""
import sys
import time
import asyncio
import argparse
from typing import Optional

import httpx

# API基础地址
BASE_URL = "http://localhost:8000"


class PPTAgentCLI:
    """PPT Agent 命令行客户端"""

    def __init__(self, base_url: str = BASE_URL):
        self.base_url = base_url
        self.current_project_id: Optional[str] = None

    async def generate(self, topic: str, preferences: dict = None):
        """启动新PPT生成"""
        print(f"\n🚀 开始生成PPT: {topic}")
        print("-" * 50)

        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(f"{self.base_url}/api/generate", json={
                "topic": topic,
                "preferences": preferences or {},
            })

            if resp.status_code != 200:
                print(f"❌ 请求失败: {resp.text}")
                return

            data = resp.json()
            self.current_project_id = data["project_id"]
            print(f"✅ 项目已创建: {data['project_id']}")
            print(f"   当前阶段: {data['current_phase']}")

            # 自动轮询进度
            await self._poll_progress(self.current_project_id)

    async def chat(self, message: str, project_id: Optional[str] = None):
        """自然语言交互"""
        pid = project_id or self.current_project_id

        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(f"{self.base_url}/api/chat", json={
                "message": message,
                "project_id": pid,
            })

            if resp.status_code != 200:
                print(f"❌ 请求失败: {resp.text}")
                return

            data = resp.json()
            action = data.get("action", "")
            msg = data.get("message", "")

            print(f"📋 [{action}] {msg}")

            if action == "generate" and "project_id" in data:
                self.current_project_id = data["project_id"]
                await self._poll_progress(self.current_project_id)
            elif action in ("continue", "revise", "rollback"):
                if pid:
                    await self._poll_progress(pid)

    async def status(self, project_id: Optional[str] = None):
        """查看项目状态"""
        pid = project_id or self.current_project_id
        if not pid:
            print("❌ 请指定项目ID")
            return

        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(f"{self.base_url}/api/project/{pid}")

            if resp.status_code != 200:
                print(f"❌ 项目不存在: {pid}")
                return

            data = resp.json()
            print(f"\n📊 项目状态")
            print(f"   ID: {data['id']}")
            print(f"   主题: {data['topic']}")
            print(f"   状态: {data['status']}")
            print(f"   当前阶段: {data['current_phase']}")
            print(f"   阶段状态: {data['phase_status']}")

            if data.get("phases_output"):
                print(f"\n   已完成阶段:")
                for phase, output in data["phases_output"].items():
                    print(f"     ✅ {phase}")

    async def list_projects(self):
        """列出所有项目"""
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(f"{self.base_url}/api/projects")

            if resp.status_code != 200:
                print(f"❌ 请求失败: {resp.text}")
                return

            data = resp.json()
            projects = data.get("projects", [])

            if not projects:
                print("\n📂 暂无项目")
                return

            print(f"\n📂 项目列表 ({len(projects)} 个)")
            print("-" * 60)
            for p in projects:
                status_icon = "✅" if p["status"] == "completed" else "🔄" if p["status"] == "processing" else "📝"
                print(f"  {status_icon} [{p['id']}] {p['topic'][:30]} | {p['status']} | {p['current_phase']}")

    async def confirm(self, project_id: Optional[str] = None):
        """确认当前阶段"""
        pid = project_id or self.current_project_id
        if not pid:
            print("❌ 请指定项目ID")
            return

        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(f"{self.base_url}/api/project/{pid}/confirm")

            if resp.status_code != 200:
                print(f"❌ 确认失败: {resp.json().get('detail', resp.text)}")
                return

            data = resp.json()
            print(f"✅ {data['message']}")

            if data.get("current_phase"):
                print(f"   下一阶段: {data['current_phase']}")
                await self._poll_progress(pid)

    async def revise(self, feedback: str, project_id: Optional[str] = None):
        """修改当前阶段"""
        pid = project_id or self.current_project_id
        if not pid:
            print("❌ 请指定项目ID")
            return

        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(f"{self.base_url}/api/project/{pid}/revise", json={
                "feedback": feedback,
            })

            if resp.status_code != 200:
                print(f"❌ 修改失败: {resp.json().get('detail', resp.text)}")
                return

            data = resp.json()
            print(f"🔄 {data['message']}")
            await self._poll_progress(pid)

    async def rollback(self, project_id: Optional[str] = None):
        """回退到上一阶段"""
        pid = project_id or self.current_project_id
        if not pid:
            print("❌ 请指定项目ID")
            return

        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(f"{self.base_url}/api/project/{pid}/rollback")

            if resp.status_code != 200:
                print(f"❌ 回退失败: {resp.json().get('detail', resp.text)}")
                return

            data = resp.json()
            print(f"⏪ {data['message']}")
            await self._poll_progress(pid)

    async def export(self, project_id: Optional[str] = None):
        """导出PPTX"""
        pid = project_id or self.current_project_id
        if not pid:
            print("❌ 请指定项目ID")
            return

        print(f"📦 正在导出项目 {pid}...")

        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.get(f"{self.base_url}/api/project/{pid}/download")

            if resp.status_code != 200:
                print(f"❌ 导出失败: {resp.text}")
                return

            # 保存文件
            content_disp = resp.headers.get("content-disposition", "")
            filename = f"ppt_{pid}.pptx"
            if "filename=" in content_disp:
                filename = content_disp.split("filename=")[-1].strip('"')

            with open(filename, "wb") as f:
                f.write(resp.content)

            print(f"✅ 已导出: {filename} ({len(resp.content)} bytes)")

    async def _poll_progress(self, project_id: str, timeout: int = 300):
        """轮询进度直到阶段完成或超时"""
        start = time.time()
        last_message = ""

        async with httpx.AsyncClient(timeout=10.0) as client:
            while time.time() - start < timeout:
                await asyncio.sleep(2)

                try:
                    resp = await client.get(f"{self.base_url}/api/project/{project_id}")
                    if resp.status_code != 200:
                        continue

                    data = resp.json()
                    phase_status = data.get("phase_status", "")

                    # 获取进度
                    prog_resp = await client.get(f"{self.base_url}/api/project/{project_id}/progress")
                    if prog_resp.status_code == 200:
                        events = prog_resp.json().get("events", [])
                        if events:
                            latest = events[-1]
                            msg = latest.get("message", "")
                            if msg != last_message:
                                progress = latest.get("progress", 0)
                                bar = self._progress_bar(progress)
                                print(f"   {bar} {msg}")
                                last_message = msg

                    if phase_status == "waiting_user":
                        print(f"\n⏸️  阶段 [{data['current_phase']}] 完成，等待确认")
                        print(f"   输入 'y' 确认 / 'r 反馈内容' 修改 / 'b' 回退")
                        return
                    elif phase_status == "failed":
                        print(f"\n❌ 阶段执行失败: {data.get('error', '未知错误')}")
                        return
                    elif data["status"] == "completed":
                        print(f"\n🎉 PPT生成完成！")
                        print(f"   使用 'export' 命令导出文件")
                        return

                except httpx.RequestError:
                    pass

        print("\n⚠️ 轮询超时")

    def _progress_bar(self, progress: float, width: int = 20) -> str:
        """生成进度条"""
        filled = int(width * progress)
        bar = "█" * filled + "░" * (width - filled)
        return f"[{bar}] {int(progress * 100)}%"

    async def interactive_mode(self):
        """交互模式 (REPL)"""
        print("=" * 60)
        print("  🎨 PPT Agent - 交互模式")
        print("=" * 60)
        print("  输入PPT主题开始生成，或使用以下命令：")
        print("    /generate <主题>  - 生成新PPT")
        print("    /status          - 查看当前项目状态")
        print("    /list            - 列出所有项目")
        print("    /confirm         - 确认当前阶段")
        print("    /revise <反馈>   - 修改当前阶段")
        print("    /rollback        - 回退到上一阶段")
        print("    /export          - 导出PPTX文件")
        print("    /use <id>        - 切换到指定项目")
        print("    /quit            - 退出")
        print("-" * 60)

        if self.current_project_id:
            print(f"  当前项目: {self.current_project_id}")
        print()

        while True:
            try:
                if self.current_project_id:
                    prompt = f"[{self.current_project_id}] > "
                else:
                    prompt = "> "

                user_input = input(prompt).strip()

                if not user_input:
                    continue

                # 处理命令
                if user_input.startswith("/"):
                    parts = user_input[1:].split(maxsplit=1)
                    cmd = parts[0].lower()
                    args = parts[1] if len(parts) > 1 else ""

                    if cmd in ("quit", "exit", "q"):
                        print("👋 再见！")
                        break
                    elif cmd == "generate" or cmd == "gen":
                        if args:
                            await self.generate(args)
                        else:
                            print("❌ 请指定主题: /generate <主题>")
                    elif cmd == "status":
                        await self.status(args or None)
                    elif cmd == "list":
                        await self.list_projects()
                    elif cmd == "confirm" or cmd == "y":
                        await self.confirm(args or None)
                    elif cmd == "revise":
                        if args:
                            await self.revise(args)
                        else:
                            print("❌ 请指定修改意见: /revise <反馈>")
                    elif cmd == "rollback" or cmd == "back":
                        await self.rollback(args or None)
                    elif cmd == "export":
                        await self.export(args or None)
                    elif cmd == "use":
                        if args:
                            self.current_project_id = args
                            print(f"✅ 已切换到项目: {args}")
                        else:
                            print("❌ 请指定项目ID: /use <id>")
                    else:
                        print(f"❌ 未知命令: /{cmd}")

                # 快捷操作
                elif user_input.lower() in ("y", "yes", "确认", "继续"):
                    await self.confirm()
                elif user_input.lower().startswith("r "):
                    await self.revise(user_input[2:])
                elif user_input.lower() in ("b", "back", "回退"):
                    await self.rollback()

                # 当作自然语言/新主题
                else:
                    await self.chat(user_input)

            except KeyboardInterrupt:
                print("\n👋 再见！")
                break
            except Exception as e:
                print(f"❌ 错误: {e}")


def main():
    parser = argparse.ArgumentParser(description="PPT Agent CLI")
    parser.add_argument("--url", default=BASE_URL, help="API服务地址")

    subparsers = parser.add_subparsers(dest="command")

    # generate
    gen_parser = subparsers.add_parser("generate", aliases=["gen"], help="生成新PPT")
    gen_parser.add_argument("topic", help="PPT主题")

    # status
    status_parser = subparsers.add_parser("status", help="查看项目状态")
    status_parser.add_argument("project_id", nargs="?", help="项目ID")

    # list
    subparsers.add_parser("list", aliases=["ls"], help="列出所有项目")

    # confirm
    confirm_parser = subparsers.add_parser("confirm", help="确认当前阶段")
    confirm_parser.add_argument("project_id", help="项目ID")

    # revise
    revise_parser = subparsers.add_parser("revise", help="修改当前阶段")
    revise_parser.add_argument("project_id", help="项目ID")
    revise_parser.add_argument("feedback", help="修改意见")

    # rollback
    rollback_parser = subparsers.add_parser("rollback", help="回退到上一阶段")
    rollback_parser.add_argument("project_id", help="项目ID")

    # export
    export_parser = subparsers.add_parser("export", help="导出PPTX")
    export_parser.add_argument("project_id", help="项目ID")

    args = parser.parse_args()
    cli = PPTAgentCLI(base_url=args.url)

    if args.command is None:
        # 无命令 → 交互模式
        asyncio.run(cli.interactive_mode())
    elif args.command in ("generate", "gen"):
        asyncio.run(cli.generate(args.topic))
    elif args.command == "status":
        asyncio.run(cli.status(args.project_id))
    elif args.command in ("list", "ls"):
        asyncio.run(cli.list_projects())
    elif args.command == "confirm":
        asyncio.run(cli.confirm(args.project_id))
    elif args.command == "revise":
        asyncio.run(cli.revise(args.feedback, args.project_id))
    elif args.command == "rollback":
        asyncio.run(cli.rollback(args.project_id))
    elif args.command == "export":
        asyncio.run(cli.export(args.project_id))


if __name__ == "__main__":
    main()
