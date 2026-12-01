"""独立后端的打包入口，直接复用已验证的桌面服务启动方式。"""

from novel2storyboard.server.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main())
