import customtkinter as ctk
from PIL import Image, ImageEnhance, ImageFilter, ImageTk
import json
import os
import sys
import tkinter as tk
import tkinter.font as tkfont
from datetime import datetime
import tkinter.messagebox as messagebox

ctk.set_appearance_mode("Dark")
ctk.set_default_color_theme("blue")

def resource_path(name):
    """只读资源（图片）路径：PyInstaller 打包后从 _MEIPASS 临时目录读取，
    直接运行 .py 时从脚本所在目录读取。"""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, name)

def data_path(name):
    """可写数据文件（pain_data.json）路径：打包后放在 exe 同目录，
    保证能正常保存/读取进度；直接运行 .py 时用脚本所在目录。"""
    if getattr(sys, "frozen", False):
        base = os.path.dirname(sys.executable)
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, name)

DATA_FILE = data_path("pain_data.json")
BG_IMAGE_FILE = resource_path("bg.jpg")    # 计时中背景（可替换为 bg.png）
BG_IDLE_FILE = resource_path("bg2.jpg")    # 空闲/未计时背景（可替换为 bg2.png）

# 窗口尺寸（与背景图片保持一致，改这里即可整体缩放）
WIN_W, WIN_H = 500, 500

# 横向布局：左右边距，让可横向展开的行（配额行/按钮行/进度条）铺开到贴近左右两边
H_MARGIN = 30             # 距离窗口左右边缘的边距
LEFT   = H_MARGIN         # 内容区左边界
RIGHT  = WIN_W - H_MARGIN # 内容区右边界
H_SPAN = RIGHT - LEFT     # 内容区横向宽度

# 按钮配色：半透明深灰质感（与暗色磨砂背景融为一体），可按喜好微调
BTN_FG     = ("#3a3a3a", "#333333")   # 默认：半透明深灰
BTN_HOVER  = ("#4d4d4d", "#464646")   # 悬停时稍微变亮
BTN_BORDER = ("#5c5c5c", "#545454")   # 1px 细描边

# 进度条颜色：计时中 magenta，空闲时灰
PROGRESS_ACTIVE_COLOR = "#ff00ff"
PROGRESS_IDLE_COLOR   = "#5c5c5c"

# 背景切换过渡动画：总帧数与每帧间隔（总时长 ≈ 帧数 × 间隔）
BG_FADE_STEPS = 12   # 越大过渡越平滑
BG_FADE_MS    = 5   # 每帧间隔毫秒

# transparent 控件的"假透明"底色：CustomTkinter 不支持真正的像素级透明，
# 这里用"背景平均色×30% + 深色×70%"模拟半透明深色玻璃的质感。
TRANSPARENT_BG_RATIO = 1            # 背景平均色保留比例（0.3 = 30% 可见）
TRANSPARENT_BG_DARK  = (20, 20, 20)   # 打底深色

class PainClock(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("⏳ 沉愁计时")
        self.geometry(f"{WIN_W}x{WIN_H}")
        self.resizable(False, False)
        # 无边框窗口：隐藏系统标题栏/边框，标题栏功能由界面内的 最小化/关闭 按钮代替
        self.overrideredirect(True)
        # 界面居中：窗口在屏幕上水平、垂直居中
        self.after(20, self._center_window)
        # Windows 无边框窗口默认不显示在任务栏（WS_EX_TOOLWINDOW），
        # 这里手动加回任务栏入口，否则最小化后无法从任务栏恢复。
        self.after(60, self._setup_taskbar_entry)
        # 无边框窗口没有系统标题栏可拖动，支持按住窗口任意空白处拖动移动
        self.bind("<Button-1>", self._start_drag)
        self.bind("<B1-Motion>", self._on_drag)

        self.load_data()
        # 总在最前端：启动时从配置恢复置顶状态
        self.attributes("-topmost", self.always_on_top)

        # 说明：CustomTkinter 的 "transparent" 是"假透明"——控件会用窗口的纯色底色把自己填满，
        # 所以放在背景图片上的文字控件背后都会有一块与图片不吻合的色块。
        # 解决办法：背景图片和所有静态文字都直接画在一个 Canvas 上（画布文字是像素级透明，
        # 文字下方能直接透出背景图片，不再有色块）；只有需要交互的控件（输入框/按钮/进度条）
        # 仍用 CustomTkinter 控件叠在画布上面。
        # （窗口底色仍设为"背景平均色 + 深色"的混合色，供 transparent 控件融合。）

        # 加载背景图片（会叠加半透明蒙层）：初始为“未计时”状态，使用 bg2（不磨砂）
        self.bg_canvas = None        # 背景画布（整张图片 + 全部静态文字都画在上面）
        self._bg_photo = None        # 当前背景图在 Tk 中的 PhotoImage（须持有引用防被回收）
        self._bg_pil = None          # 当前显示的背景 PIL 图像（用于过渡动画插值）
        self._bg_frames = None       # 过渡动画帧缓冲
        self._bg_anim_id = None      # 过渡动画进行中 after 的 id
        self.set_background(BG_IDLE_FILE, blur=False, animate=False)

        # ---------- 控件直接叠在背景画布上（文字行全部交给画布，避免色块）----------
        quota_frame = ctk.CTkFrame(self, fg_color="transparent", width=H_SPAN, height=28)
        quota_frame.pack_propagate(False)   # 固定行宽高，不被子组件撑回，确保左右铺开

        ctk.CTkLabel(quota_frame, text="每日配额（分钟）：", font=("DengXian", 13)).pack(side="left", padx=5)

        self.quota_var = ctk.StringVar(value=str(self.quota_minutes))
        self.quota_entry = ctk.CTkEntry(
            quota_frame, width=60, textvariable=self.quota_var, justify="center",
            font=("DengXian", 13), corner_radius=6, border_width=1,
            fg_color=("#2a2a2a", "#2a2a2a"),
            border_color=("#5c5c5c", "#545454")
        )
        self.quota_entry.pack(side="left", padx=5)

        self.set_quota_btn = ctk.CTkButton(
            quota_frame, text="修改配额", width=70, height=28, command=self.set_quota,
            font=("DengXian", 12), corner_radius=6, border_width=1,
            fg_color=BTN_FG, hover_color=BTN_HOVER, border_color=BTN_BORDER
        )
        self.set_quota_btn.pack(side="right", padx=5)   # 靠右，与左侧的标签+输入框左右铺开

        self.progress = ctk.CTkProgressBar(
            self, width=H_SPAN, height=6,
            fg_color=("#2e2e2e", "#2e2e2e"),
            progress_color=PROGRESS_IDLE_COLOR   # 初始为未计时状态：灰色
        )
        self.update_progress()

        btn_frame = ctk.CTkFrame(self, fg_color="transparent", width=H_SPAN, height=30)
        btn_frame.pack_propagate(False)   # 固定行宽高，不被子组件撑回，确保左右铺开

        self.start_btn = ctk.CTkButton(
            btn_frame, text="▶ 沉愁开始", width=110, height=30,
            font=("DengXian", 13), command=self.start_timer, corner_radius=6, border_width=1,
            fg_color=BTN_FG, hover_color=BTN_HOVER, border_color=BTN_BORDER
        )
        self.start_btn.pack(side="left", padx=8)

        self.pause_btn = ctk.CTkButton(
            btn_frame, text="⏸ 暂停", width=110, height=30,
            font=("DengXian", 13), command=self.pause_timer,
            state="disabled", corner_radius=6, border_width=1,
            fg_color=BTN_FG, hover_color=BTN_HOVER, border_color=BTN_BORDER
        )
        self.pause_btn.pack(side="right", padx=8)   # 靠右，与左侧的"沉愁开始"左右铺开

        # ---------- 自定义窗口控制按钮（无边框窗口的 置顶/最小化/关闭，放在界面右上角）----------
        self.pin_btn = ctk.CTkButton(
            self, text="置顶", width=46, height=20, command=self.toggle_always_on_top,
            font=("DengXian", 11), corner_radius=10, border_width=0,
            fg_color=("#2f2f2f", "#2f2f2f"), hover_color=("#4d4d4d", "#4d4d4d"),
            text_color=("#8a8a8a", "#8a8a8a")
        )
        self.min_btn = ctk.CTkButton(
            self, text="—", width=20, height=20, command=self.minimize_window,
            font=("Segoe UI", 12), corner_radius=13, border_width=0,
            fg_color=("#2f2f2f", "#2f2f2f"), hover_color=("#4d4d4d", "#4d4d4d"),
            text_color=("white", "white")
        )
        self.close_btn = ctk.CTkButton(
            self, text="✕", width=20, height=20, command=self.on_close,
            font=("Segoe UI", 12), corner_radius=13, border_width=0,
            fg_color=("#2f2f2f", "#2f2f2f"), hover_color=("#c42b1c", "#c42b1c"),
            text_color=("white", "white")
        )
        # 右上角（从左到右）：置顶 → 最小化 → 关闭（按钮间距 8px，关闭紧贴右边缘）
        self.pin_btn.place(x=WIN_W - 28 - 28, y=10, anchor="e")
        self.min_btn.place(x=WIN_W - 0 - 20 - 8, y=10, anchor="e")
        self.close_btn.place(x=WIN_W - 0, y=10, anchor="e")
        self._update_pin_btn()

        # ---------- 排版：文字行画在背景画布上（无底色），控件行用 place 铺开，整组垂直居中 ----------
        # 间距节奏（自上而下）：标题 → 配额行 → “今日剩余”(说明文字贴近大数字) → 大数字(视觉主角，
        # 四周留更多呼吸空间) → 进度条 → 操作按钮 → 状态 → 底部提示。间距由 gaps 控制，可微调。
        self.update_idletasks()
        cx = WIN_W // 2

        def _linespace(family, size):
            """画布文字没有 winfo_reqheight，用字体精确测量一行文字的高度。"""
            return tkfont.Font(family=family, size=size).metrics("linespace")

        # 每行：("text", 名称, 文本, 字体, 颜色) 画在画布上，或 ("widget", None, 控件) 用 place 铺开
        rows = [
            ("text",  "title",  "沉愁计时",              ("DengXian Light", 25),  "white"),
            ("widget", None,     quota_frame),
            ("text",  "today",  "今日剩余",              ("DengXian", 12),        "white"),
            ("text",  "time",   self.format_time(self.remaining_seconds),
                                                          ("DengXian Light", 150), "white"),
            ("widget", None,     self.progress),
            ("widget", None,     btn_frame),
            ("text",  "status", "就绪",                  ("DengXian", 9),        "gray"),
            ("text",  "footer", "每天 0 点自动重置配额",  ("DengXian", 9),         "gray"),
        ]
        gaps = [6, 10, 4, 4, 10, 0, 0, 0]   # 各段之间的间距（最后一段之后为 0）

        total_h = sum(
            (r[2].winfo_reqheight() if r[0] == "widget" else _linespace(r[3][0], r[3][1]))
            for r in rows
        ) + sum(gaps[:-1])
        y = (WIN_H - total_h) // 2
        for r, g in zip(rows, gaps):
            if r[0] == "widget":
                w = r[2]
                h = w.winfo_reqheight()
                w.place(x=LEFT, y=y + h // 2, anchor="w")   # 控件行铺满内容区
            else:
                _, name, text, font, fill = r
                h = _linespace(font[0], font[1])
                item = self.bg_canvas.create_text(
                    cx, y + h // 2, text=text, font=font, fill=fill, anchor="center"
                )
                setattr(self, f"_{name}_item", item)   # 记录 item，供后续更新文本/颜色
            y += h + g

        self.timer_running = False
        self.timer_paused = False
        self.update_id = None

        self.last_date = self.data.get("last_date", datetime.now().strftime("%Y-%m-%d"))
        self.check_reset()
        self.refresh_display()

        self.protocol("WM_DELETE_WINDOW", self.on_close)

    def _center_window(self):
        """窗口在屏幕上水平、垂直居中"""
        ww, wh = self.winfo_width(), self.winfo_height()
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        if ww > 1 and wh > 1:
            self.geometry(f"+{(sw - ww) // 2}+{(sh - wh) // 2}")

    # ---------- 无边框窗口支持：任务栏入口 / 最小化 / 拖拽移动 ----------
    def _setup_taskbar_entry(self):
        """Windows 无边框窗口默认没有任务栏入口（tkinter 会给它加上 WS_EX_TOOLWINDOW）。
        这里去掉 WS_EX_TOOLWINDOW 并加上 WS_EX_APPWINDOW，让窗口能出现在任务栏，
        这样「最小化」按钮可以正常最小化到任务栏，并能从任务栏点击恢复。"""
        if os.name != "nt":
            return
        try:
            import ctypes
            GWL_EXSTYLE = -20
            WS_EX_APPWINDOW  = 0x00040000
            WS_EX_TOOLWINDOW = 0x00000080
            SW_HIDE, SW_SHOW = 0, 5
            hwnd = ctypes.windll.user32.GetParent(self.winfo_id())
            style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            style &= ~WS_EX_TOOLWINDOW
            style |= WS_EX_APPWINDOW
            ctypes.windll.user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style)
            # 窗口显示后修改样式，任务栏不会自动刷新；隐藏再显示一次强制刷新任务栏按钮
            ctypes.windll.user32.ShowWindow(hwnd, SW_HIDE)
            ctypes.windll.user32.ShowWindow(hwnd, SW_SHOW)
        except Exception as e:
            print("设置任务栏入口失败（不影响使用，只是最小化可能无法从任务栏恢复）：", e)

    def minimize_window(self):
        """界面内的「最小化」按钮：最小化到任务栏。
        Tk 的 iconify() 对无边框窗口会报错（override-redirect flag is set），
        因此 Windows 下直接用 Win32 ShowWindow(SW_MINIMIZE) 最小化。"""
        if os.name == "nt":
            try:
                import ctypes
                SW_MINIMIZE = 6
                hwnd = ctypes.windll.user32.GetParent(self.winfo_id())
                ctypes.windll.user32.ShowWindow(hwnd, SW_MINIMIZE)
                return
            except Exception as e:
                print("最小化失败：", e)
        self.iconify()

    # ---------- 总在最前端（置顶）开关 ----------
    def toggle_always_on_top(self):
        """「置顶」按钮：切换窗口是否总在最前端，并保存到配置。"""
        self.always_on_top = not self.always_on_top
        self.attributes("-topmost", self.always_on_top)
        self._update_pin_btn()
        self.save_data()

    def _update_pin_btn(self):
        """根据置顶状态刷新按钮外观：置顶时金色文字+亮灰底，否则暗灰。"""
        if self.always_on_top:
            self.pin_btn.configure(
                fg_color=("#4d4d4d", "#464646"),
                text_color=("#ea00ff", "#ff00ff"),
            )
        else:
            self.pin_btn.configure(
                fg_color=("#2f2f2f", "#2f2f2f"),
                text_color=("#8a8a8a", "#8a8a8a"),
            )

    def _start_drag(self, event):
        """开始拖拽移动窗口：记录按下点与窗口左上角的偏移。"""
        # 在按钮/输入框上按下时不做窗口拖拽，避免误拖
        if isinstance(event.widget, (ctk.CTkButton, ctk.CTkEntry)):
            return
        self._drag_off_x = event.x_root - self.winfo_x()
        self._drag_off_y = event.y_root - self.winfo_y()

    def _on_drag(self, event):
        """拖拽移动窗口到鼠标位置。"""
        if not hasattr(self, "_drag_off_x"):
            return
        self.geometry(f"+{event.x_root - self._drag_off_x}+{event.y_root - self._drag_off_y}")

    # ---------- 背景图片叠加半透明蒙层（支持淡入淡出切换）----------
    def set_background(self, path, blur=True, animate=True):
        """加载指定背景图片并设为窗口背景；可随时切换。

        blur=True 时做高斯磨砂处理（计时中 bg 的效果）；
        blur=False 时保留原图清晰度（空闲时 bg2 的效果）。
        animate=True 时在两幅背景之间做淡入淡出过渡动画。"""
        new_pil = self._process_background(path, blur)
        if new_pil is None:
            # 没有图片或加载失败，使用纯色背景
            self.configure(fg_color=("#2b2b2b", "#2b2b2b"))
            return

        if animate and self._bg_pil is not None and self.bg_canvas is not None:
            self._start_background_fade(new_pil)
        else:
            self._apply_background_image(new_pil)

    def _process_background(self, path, blur):
        """读取并处理背景图片（缩放 + 可选磨砂 + 压暗蒙层），返回 RGB PIL 图像；失败返回 None。"""
        if not os.path.exists(path):
            return None
        try:
            # 打开图片并转为 RGBA
            img = Image.open(path).convert("RGBA")
            img = img.resize((WIN_W, WIN_H), Image.Resampling.LANCZOS)

            # 磨砂效果：对整张背景做高斯模糊，让画面呈现"磨砂玻璃"质感。
            # blur_radius 越大磨砂感越强；blur=False（如 bg2）时不做模糊，保留原图清晰度。
            blur_radius = 2 if blur else 0
            if blur_radius > 0:
                img = img.filter(ImageFilter.GaussianBlur(radius=blur_radius))

            # 创建半透明黑色蒙层 (alpha=80，约31%不透明度，你可以调整这个值)
            overlay = Image.new('RGBA', img.size, (0, 0, 0, 80))
            # 合成图片
            combined = Image.alpha_composite(img, overlay)
            # 转为 RGB（CTkImage 需要 RGB 模式）
            return combined.convert("RGB")
        except Exception as e:
            print(f"背景图片加载失败（{path}），使用纯色背景：", e)
            return None

    def _apply_background_image(self, pil):
        """把处理好的 PIL 图像设为背景画布的底图，并同步窗口底色（供 transparent 控件融合）。

        Canvas 上的文字是像素级透明，文字下方直接就是这张图片，不会再有"假透明"的色块。"""
        avg = pil.resize((1, 1)).getpixel((0, 0))
        r = TRANSPARENT_BG_RATIO
        blended = tuple(
            int(round(avg[i] * r + TRANSPARENT_BG_DARK[i] * (1 - r))) for i in range(3)
        )
        bg_hex = "#%02x%02x%02x" % blended
        self.configure(fg_color=bg_hex)

        self._bg_pil = pil
        self._bg_photo = ImageTk.PhotoImage(pil)   # 持有引用，防止 PhotoImage 被回收
        if self.bg_canvas is None:
            # 首次：创建铺满整个窗口的背景画布（最早创建，天然在最底层，控件叠在上面）
            self.bg_canvas = tk.Canvas(self, highlightthickness=0, bd=0, bg=bg_hex)
            self.bg_canvas.place(x=0, y=0, relwidth=1, relheight=1)
            self._bg_img_item = self.bg_canvas.create_image(0, 0, anchor="nw", image=self._bg_photo)
        else:
            # 背景切换（含淡入淡出动画的每一帧）：直接换画布底图
            self.bg_canvas.configure(bg=bg_hex)
            self.bg_canvas.itemconfig(self._bg_img_item, image=self._bg_photo)

    def _start_background_fade(self, new_pil):
        """在旧背景与 new_pil 之间逐帧插值，实现淡入淡出过渡。"""
        # 取消上一次未完成的过渡动画，避免两段动画叠加冲突
        if self._bg_anim_id is not None:
            try:
                self.after_cancel(self._bg_anim_id)
            except Exception:
                pass
            self._bg_anim_id = None

        steps = BG_FADE_STEPS
        # 从旧背景到新背景逐帧线性插值（i/steps 从 1/steps 渐增到 1）
        self._bg_frames = [Image.blend(self._bg_pil, new_pil, i / steps) for i in range(1, steps + 1)]
        self._bg_step = 0

        def _tick():
            self._bg_step += 1
            if self._bg_step <= len(self._bg_frames):
                self._apply_background_image(self._bg_frames[self._bg_step - 1])
            if self._bg_step < len(self._bg_frames):
                self._bg_anim_id = self.after(BG_FADE_MS, _tick)
            else:
                # 动画结束：确保最终落在完整的新背景上
                self._bg_anim_id = None
                self._bg_frames = None
                self._apply_background_image(new_pil)

        self._bg_anim_id = self.after(BG_FADE_MS, _tick)

    def apply_state_visuals(self):
        """计时中（计时器运行且未暂停）：bg（磨砂）+ 进度条 #ff00ff；
        其余空闲状态：bg2（不磨砂）+ 进度条 #5c5c5c。"""
        if self.timer_running and not self.timer_paused:
            self.set_background(BG_IMAGE_FILE, blur=True)
            self.progress.configure(progress_color=PROGRESS_ACTIVE_COLOR)
        else:
            self.set_background(BG_IDLE_FILE, blur=False)
            self.progress.configure(progress_color=PROGRESS_IDLE_COLOR)

    # ---------- 其余所有方法完全不变（与上一版本相同） ----------
    def load_data(self):
        if os.path.exists(DATA_FILE):
            with open(DATA_FILE, "r", encoding="utf-8") as f:
                self.data = json.load(f)
        else:
            self.data = {}
        self.quota_minutes = self.data.get("quota_minutes", 30)
        self.remaining_seconds = self.data.get("remaining_seconds", self.quota_minutes * 60)
        self.last_date = self.data.get("last_date", datetime.now().strftime("%Y-%m-%d"))
        self.always_on_top = self.data.get("always_on_top", False)

    def save_data(self):
        self.data["quota_minutes"] = self.quota_minutes
        self.data["remaining_seconds"] = self.remaining_seconds
        self.data["last_date"] = self.last_date
        self.data["always_on_top"] = self.always_on_top
        with open(DATA_FILE, "w", encoding="utf-8") as f:
            json.dump(self.data, f, indent=2)

    def check_reset(self):
        today = datetime.now().strftime("%Y-%m-%d")
        if self.last_date != today:
            self.remaining_seconds = self.quota_minutes * 60
            self.last_date = today
            if self.timer_running:
                self.stop_timer()
            self.save_data()
            self.refresh_display()

    def format_time(self, seconds):
        if seconds < 0:
            seconds = 0
        m, s = divmod(int(seconds), 60)
        return f"{m:02d}:{s:02d}"

    def update_progress(self):
        if self.quota_minutes * 60 > 0:
            ratio = self.remaining_seconds / (self.quota_minutes * 60)
            self.progress.set(max(0, min(1, ratio)))
        else:
            self.progress.set(0)

    def refresh_display(self):
        self.bg_canvas.itemconfig(self._time_item, text=self.format_time(self.remaining_seconds))
        self.update_progress()
        if self.remaining_seconds <= 0:
            self.start_btn.configure(state="disabled", text="配额已用完")
            self.bg_canvas.itemconfig(self._status_item, text="您今天不再被允许痛苦")
        else:
            self.start_btn.configure(state="normal", text="▶ 沉愁开始")
            self.bg_canvas.itemconfig(self._status_item, text="就绪", fill="gray")

    def set_quota(self):
        try:
            new_quota = int(self.quota_var.get())
            if new_quota <= 0:
                messagebox.showerror("错误", "配额必须大于 0")
                return
            self.quota_minutes = new_quota
            used = self.quota_minutes * 60 - self.remaining_seconds
            if used < 0:
                used = 0
            self.remaining_seconds = max(0, self.quota_minutes * 60 - used)
            self.save_data()
            self.refresh_display()
            self.bg_canvas.itemconfig(self._status_item, text="配额已更新", fill="grey")
        except ValueError:
            messagebox.showerror("错误", "请输入有效数字")

    def start_timer(self):
        if self.remaining_seconds <= 0:
            messagebox.showinfo("提示", "今日配额已用完，请明天再试")
            return
        if self.timer_running:
            return
        self.timer_running = True
        self.timer_paused = False
        self.bg_canvas.itemconfig(self._time_item, text=self.format_time(self.remaining_seconds), fill="magenta")
        self.start_btn.configure(state="disabled")
        self.pause_btn.configure(state="normal", text="⏸ 暂停")
        self.bg_canvas.itemconfig(self._status_item, text="沉愁进行中...", fill="magenta")
        self.apply_state_visuals()   # 计时中 → 切换到 bg + 进度条 #ff00ff
        self.update_timer()

    def update_timer(self):
        if not self.timer_running or self.timer_paused:
            return
        if self.remaining_seconds > 0:
            self.remaining_seconds -= 1
            self.save_data()
            self.bg_canvas.itemconfig(self._time_item, text=self.format_time(self.remaining_seconds))
            self.update_progress()
            self.update_id = self.after(1000, self.update_timer)
        else:
            self.stop_timer()
            self.bg_canvas.itemconfig(self._status_item, text="您今天不再被允许痛苦", fill="magenta")
            messagebox.showinfo("沉愁结束", "您今天不再被允许痛苦，明天再来。")

    def pause_timer(self):
        if not self.timer_running:
            return
        if self.timer_paused:
            self.timer_paused = False
            self.pause_btn.configure(text="⏸ 暂停")
            self.bg_canvas.itemconfig(self._status_item, text="沉愁继续...", fill="magenta")
            self.bg_canvas.itemconfig(self._time_item, text=self.format_time(self.remaining_seconds), fill="magenta")
            self.update_timer()
        else:
            self.timer_paused = True
            self.pause_btn.configure(text="▶ 继续")
            self.bg_canvas.itemconfig(self._status_item, text="已暂停", fill="grey")
            self.bg_canvas.itemconfig(self._time_item, text=self.format_time(self.remaining_seconds), fill="white")
            if self.update_id:
                self.after_cancel(self.update_id)
                self.update_id = None
            self.save_data()
        self.apply_state_visuals()   # 暂停/继续 → 切回 bg2 / 切到 bg（进度条同步变色）

    def stop_timer(self):
        self.timer_running = False
        self.timer_paused = False
        if self.update_id:
            self.after_cancel(self.update_id)
            self.update_id = None
        self.pause_btn.configure(state="disabled", text="⏸ 暂停")
        self.save_data()
        self.apply_state_visuals()   # 停止计时 → 切回 bg2 + 进度条 #5c5c5c
        self.refresh_display()

    def on_close(self):
        if self.timer_running and not self.timer_paused:
            self.save_data()
        self.destroy()

if __name__ == "__main__":
    app = PainClock()
    app.mainloop()