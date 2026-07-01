#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
五子棋联机对战游戏
- 双方使用同一客户端
- 左侧棋盘，右侧控制面板
- 创建/加入房间通过弹窗输入信息
- 开局前支持交换黑白
"""

import tkinter as tk
from tkinter import ttk
from typing import Optional, Callable
import socket
import threading
import json

# ── 游戏常量 ──
BOARD_SIZE = 15
CELL_SIZE = 38
MARGIN = 28
BOARD_PX = MARGIN * 2 + CELL_SIZE * (BOARD_SIZE - 1)
PIECE_R = CELL_SIZE // 2 - 3
DOT_R = 4

EMPTY, BLACK, WHITE = 0, 1, 2

# ── 网络消息类型 ──
MSG_READY      = "ready"
MSG_MOVE       = "move"
MSG_RESIGN     = "resign"
MSG_RESTART    = "restart_request"
MSG_RESTART_OK = "restart_accept"
MSG_RESTART_NO = "restart_decline"
MSG_SWAP       = "swap_request"
MSG_SWAP_OK    = "swap_accept"
MSG_SWAP_NO    = "swap_decline"
MSG_DISCONNECT = "disconnect"


# ═════════════════════════  消息弹窗  ═════════════════════════

class Popup(tk.Toplevel):
    """统一消息/确认弹窗"""

    STYLE = {
        "info":    {"icon": "ℹ️",  "title": "提示",    "fg": "#5b9bd5"},
        "error":   {"icon": "❌",  "title": "错误",    "fg": "#e06060"},
        "win":     {"icon": "🎉",  "title": "你赢了!", "fg": "#4caf50", "btn": "太棒了!"},
        "lose":    {"icon": "😞",  "title": "你输了",  "fg": "#e06060", "btn": "再来一局"},
        "draw":    {"icon": "🤝",  "title": "平局",    "fg": "#ff9800", "btn": "好的"},
        "confirm": {"icon": "❓",  "title": "确认",    "fg": "#5b9bd5",
                     "btn_ok": "同意", "btn_cancel": "拒绝"},
    }

    _instance: Optional["Popup"] = None

    @classmethod
    def close_existing(cls):
        if cls._instance is not None:
            try:
                cls._instance.destroy()
            except tk.TclError:
                pass
            cls._instance = None

    def __init__(self, parent, style_key: str, message: str, callback=None):
        Popup.close_existing()
        self.callback = callback
        style = self.STYLE.get(style_key, self.STYLE["info"])
        super().__init__(parent)
        Popup._instance = self

        self.title(style["title"])
        self.configure(bg="white")
        self.resizable(False, False)
        self.transient(parent)

        frame = tk.Frame(self, bg="white", padx=24, pady=16)
        frame.pack(fill=tk.BOTH, expand=True)

        msg_frame = tk.Frame(frame, bg="white")
        msg_frame.pack(fill=tk.BOTH, expand=True, pady=(8, 16))

        tk.Label(msg_frame, text=style["icon"], font=("Segoe UI Emoji", 28),
                 bg="white").pack(pady=(0, 8))

        tk.Label(msg_frame, text=message, bg="white", fg="#333",
                 font=("Microsoft YaHei", 11), wraplength=320,
                 justify=tk.CENTER).pack()

        btn_frame = tk.Frame(frame, bg="white")
        btn_frame.pack(fill=tk.X)

        if style_key == "confirm":
            tk.Button(btn_frame, text=style["btn_ok"], bg="#4caf50",
                      fg="white", relief=tk.FLAT,
                      font=("Microsoft YaHei", 10), padx=24, pady=4,
                      cursor="hand2",
                      command=lambda: self._dismiss(True)).pack(side=tk.RIGHT, padx=(4, 0))
            tk.Button(btn_frame, text=style["btn_cancel"], bg="#bbb",
                      fg="white", relief=tk.FLAT,
                      font=("Microsoft YaHei", 10), padx=24, pady=4,
                      cursor="hand2",
                      command=lambda: self._dismiss(False)).pack(side=tk.RIGHT)
        else:
            btn_bg = style["fg"]
            btn = tk.Button(btn_frame, text=style.get("btn", "确定"),
                            bg=btn_bg, fg="white", relief=tk.FLAT,
                            font=("Microsoft YaHei", 10), padx=32, pady=4,
                            cursor="hand2", command=self._dismiss)
            btn.pack()

        self._center(parent)
        self.grab_set()
        self.focus_set()
        self.protocol("WM_DELETE_WINDOW", self._dismiss)
        self.bind("<Return>", lambda e: self._dismiss())
        self.bind("<Escape>", lambda e: self._dismiss())

    def _center(self, parent):
        """将弹窗居中于父窗口（父窗口尺寸异常时用屏幕居中）"""
        self.update_idletasks()
        pw, ph = parent.winfo_width(), parent.winfo_height()
        px, py = parent.winfo_x(), parent.winfo_y()
        w, h = self.winfo_reqwidth(), self.winfo_reqheight()
        # 父窗口尚未完全渲染时用屏幕居中兜底
        if pw < 50 or ph < 50:
            sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
            x, y = (sw - w) // 2, (sh - h) // 2
        else:
            x, y = px + (pw - w) // 2, py + (ph - h) // 2
        self.geometry(f"{w}x{h}+{x}+{y}")

    def _dismiss(self, result=None):
        Popup._instance = None
        cb, self.callback = self.callback, None
        try:
            self.destroy()
        except tk.TclError:
            pass
        if cb:
            cb(result)


# ═════════════════════════  输入弹窗  ═════════════════════════

class InputPopup(tk.Toplevel):
    """带输入框的弹窗"""

    @classmethod
    def create_room(cls, parent, callback):
        """callback(vals: list) 其中 vals[0] 是端口号字符串"""
        return cls(parent, "创建房间", "🎯",
                   [("监听端口", "8888")], callback)

    @classmethod
    def join_room(cls, parent, callback):
        """callback(vals: list) 其中 vals[0]=IP, vals[1]=端口字符串"""
        return cls(parent, "加入房间", "🔗",
                   [("IP 地址", "127.0.0.1"), ("端口", "8888")], callback)

    def __init__(self, parent, title: str, icon: str,
                 fields, callback):
        """
        fields: [(label, default_value), ...]
        callback: 用户点击「确定」时收到 [val_str, ...]
        """
        super().__init__(parent)
        self.callback = callback
        self.title(title)
        self.configure(bg="white")
        self.resizable(False, False)
        self.transient(parent)

        frame = tk.Frame(self, bg="white")
        frame.pack(fill=tk.BOTH, expand=True, padx=28, pady=20)

        tk.Label(frame, text=f"{icon}  {title}", bg="white", fg="#444",
                 font=("Microsoft YaHei", 14, "bold")).pack(pady=(0, 16))

        entries = []
        for label, default in fields:
            rf = tk.Frame(frame, bg="white")
            rf.pack(fill=tk.X, pady=4)
            tk.Label(rf, text=label, bg="white", fg="#555",
                     font=("Microsoft YaHei", 10), width=8, anchor=tk.W).pack(side=tk.LEFT)
            var = tk.StringVar(value=default)
            entry = tk.Entry(rf, textvariable=var, width=14,
                             font=("Consolas", 11), relief=tk.SOLID, bd=1)
            entry.pack(side=tk.RIGHT, fill=tk.X, expand=True)
            entry.select_range(0, tk.END)
            entry.focus_set()
            entries.append((label, var))

        btn_frame = tk.Frame(frame, bg="white")
        btn_frame.pack(fill=tk.X, pady=(16, 0))

        tk.Button(btn_frame, text="取消", bg="#bbb", fg="white",
                  relief=tk.FLAT, font=("Microsoft YaHei", 10),
                  padx=24, pady=4, cursor="hand2",
                  command=self._cancel).pack(side=tk.RIGHT, padx=(4, 0))

        confirm_btn = tk.Button(btn_frame, text="确定", bg="#5b9bd5",
                                fg="white", relief=tk.FLAT,
                                font=("Microsoft YaHei", 10),
                                padx=24, pady=4, cursor="hand2",
                                command=lambda: self._confirm([v for _, v in entries]))
        confirm_btn.pack(side=tk.RIGHT)

        self._center(parent)
        self.grab_set()
        self.focus_set()
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.bind("<Return>", lambda e: self._confirm([v for _, v in entries]))
        self.bind("<Escape>", lambda e: self._cancel())

        self.entries = entries

    def _center(self, parent):
        """将弹窗居中于父窗口（父窗口尺寸异常时用屏幕居中）"""
        self.update_idletasks()
        pw, ph = parent.winfo_width(), parent.winfo_height()
        px, py = parent.winfo_x(), parent.winfo_y()
        w, h = self.winfo_reqwidth(), self.winfo_reqheight()
        # 父窗口尚未完全渲染时用屏幕居中兜底
        if pw < 50 or ph < 50:
            sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
            x, y = (sw - w) // 2, (sh - h) // 2
        else:
            x, y = px + (pw - w) // 2, py + (ph - h) // 2
        self.geometry(f"{w}x{h}+{x}+{y}")

    def _confirm(self, vars):
        cb, self.callback = self.callback, None
        vals = [v.get().strip() for v in vars]
        try:
            self.destroy()
        except tk.TclError:
            pass
        if cb:
            cb(vals)

    def _cancel(self):
        self.callback = None
        try:
            self.destroy()
        except tk.TclError:
            pass


# ── 快捷弹窗 ──

def popup_info(parent, msg):
    Popup(parent, "info", msg)

def popup_error(parent, msg):
    Popup(parent, "error", msg)

def popup_result(parent, msg, is_win):
    if is_win is None:
        Popup(parent, "draw", msg)
    elif is_win:
        Popup(parent, "win", msg)
    else:
        Popup(parent, "lose", msg)

def popup_confirm(parent, msg, callback):
    Popup(parent, "confirm", msg, callback=callback)


# ═════════════════════════  主游戏类  ═════════════════════════

class Gomoku:
    def __init__(self, root):
        self.root = root
        self.root.title("五子棋联机对战")
        self.root.configure(bg="#f0f0f0")
        self.root.resizable(False, False)

        # ── 游戏状态 ──
        self.board = [[EMPTY] * BOARD_SIZE for _ in range(BOARD_SIZE)]
        self.current_player = BLACK
        self.my_color = EMPTY
        self.my_turn = False
        self.game_over = False
        self.last_move = None
        self._first_move_made = False   # 标记是否已走第一步（用于控制交换黑白按钮）

        # ── 网络状态 ──
        self.connected = False
        self.is_server = False
        self.restart_pending = False
        self.swap_pending = False
        self.running = True

        self.server_sock = None
        self.conn = None
        self.client_sock = None
        self._result_shown = False

        self._build_ui()

    # ═══════════════════  GUI  ═══════════════════

    def _build_ui(self):
        self.root.rowconfigure(0, weight=1)
        self.root.columnconfigure(0, weight=1)

        # 先完成布局，锁定最小尺寸，防止最小化恢复时窗口消失
        self.root.update_idletasks()
        self.root.minsize(self.root.winfo_reqwidth(), self.root.winfo_reqheight())
        # 绑定窗口恢复事件，最小化后能正常还原
        self.root.bind("<Map>", self._on_map)

        outer = ttk.Frame(self.root, padding=8)
        outer.grid(row=0, column=0, sticky="nsew")
        self._mapped = True

        # ── 棋盘 ──
        bf = ttk.Frame(outer)
        bf.pack(side=tk.LEFT, padx=(0, 10))

        self.cv = tk.Canvas(bf, width=BOARD_PX, height=BOARD_PX,
                             bg="#DEB887", highlightthickness=1,
                             highlightbackground="#b0a080")
        self.cv.pack()
        self.cv.bind("<Button-1>", self._on_click)

        # ── 控制面板 ──
        ctrl = ttk.Frame(outer, width=180)
        ctrl.pack(side=tk.RIGHT, fill=tk.Y)
        ctrl.pack_propagate(False)

        ttk.Label(ctrl, text="五子棋", font=("Microsoft YaHei", 18, "bold"),
                  foreground="#444").pack(pady=(0, 5))
        ttk.Separator(ctrl, orient="horizontal").pack(fill=tk.X, pady=(0, 8))

        # 连接按钮组
        self.btn_create = ttk.Button(ctrl, text="🎯  创建房间",
                                     command=self._create_room)
        self.btn_create.pack(fill=tk.X, pady=2)

        self.btn_join = ttk.Button(ctrl, text="🔗  加入房间",
                                    command=self._join_room)
        self.btn_join.pack(fill=tk.X, pady=2)

        ttk.Separator(ctrl, orient="horizontal").pack(fill=tk.X, pady=6)

        # 游戏按钮
        self.btn_swap = ttk.Button(ctrl, text="🔁  交换黑白",
                                    command=self._request_swap,
                                    state=tk.DISABLED)
        self.btn_swap.pack(fill=tk.X, pady=2)

        self.btn_resign = ttk.Button(ctrl, text="🏳️  认输",
                                      command=self._resign,
                                      state=tk.DISABLED)
        self.btn_resign.pack(fill=tk.X, pady=2)

        self.btn_restart = ttk.Button(ctrl, text="🔄  重新开始",
                                       command=self._request_restart,
                                       state=tk.DISABLED)
        self.btn_restart.pack(fill=tk.X, pady=2)

        # 状态
        ttk.Separator(ctrl, orient="horizontal").pack(fill=tk.X, pady=6)

        self.status_var = tk.StringVar(value="⏳ 等待操作...")
        ttk.Label(ctrl, textvariable=self.status_var,
                  font=("Microsoft YaHei", 10), foreground="#555",
                  wraplength=170, justify=tk.CENTER).pack(fill=tk.X, pady=2)

        # 回合指示
        self.indicator_frame = ttk.Frame(ctrl)
        self.indicator_frame.pack(fill=tk.X, pady=4)
        self.indicator_cv = tk.Canvas(self.indicator_frame, width=30, height=30,
                                       highlightthickness=0)
        self.indicator_cv.pack(side=tk.LEFT, padx=(0, 6))
        self.indicator_label = ttk.Label(self.indicator_frame,
                                          text="等待游戏开始",
                                          font=("Microsoft YaHei", 9),
                                          foreground="#888")
        self.indicator_label.pack(side=tk.LEFT)

        # 日志
        ttk.Separator(ctrl, orient="horizontal").pack(fill=tk.X, pady=6)
        ttk.Label(ctrl, text="消息记录", font=("Microsoft YaHei", 9),
                  foreground="#888").pack(anchor=tk.W)

        self.log_text = tk.Text(ctrl, height=8, width=28, state=tk.DISABLED,
                                 font=("Microsoft YaHei", 8), fg="#444",
                                 bg="#fafafa", relief=tk.FLAT, borderwidth=2)
        self.log_text.pack(fill=tk.BOTH, expand=True, pady=(3, 0))

        self._draw_board()
        self._update_indicator()


    def _on_map(self, event=None):
        "窗口从最小化恢复时，重新绘制棋盘和指示器"
        if not getattr(self, "_mapped", False):
            return
        self._draw_board()
        self._update_indicator()

    # ── 棋盘绘制 ──

    def _draw_board(self):
        cv = self.cv
        cv.delete("all")
        cv.create_rectangle(0, 0, BOARD_PX, BOARD_PX, fill="#DEB887", outline="")

        for i in range(BOARD_SIZE):
            x = MARGIN + i * CELL_SIZE
            cv.create_line(MARGIN, x, MARGIN + (BOARD_SIZE - 1) * CELL_SIZE, x,
                           fill="#5a4a3a", width=1)
            cv.create_line(x, MARGIN, x, MARGIN + (BOARD_SIZE - 1) * CELL_SIZE,
                           fill="#5a4a3a", width=1)

        for r, c in [(3,3), (3,11), (11,3), (11,11), (7,7)]:
            px = MARGIN + c * CELL_SIZE
            py = MARGIN + r * CELL_SIZE
            cv.create_oval(px - DOT_R, py - DOT_R, px + DOT_R, py + DOT_R,
                           fill="#5a4a3a", outline="")

        for r in range(BOARD_SIZE):
            for c in range(BOARD_SIZE):
                v = self.board[r][c]
                if v == EMPTY:
                    continue
                x = MARGIN + c * CELL_SIZE
                y = MARGIN + r * CELL_SIZE
                if v == BLACK:
                    cv.create_oval(x - PIECE_R, y - PIECE_R, x + PIECE_R, y + PIECE_R,
                                   fill="#1a1a1a", outline="#333", width=1)
                    cv.create_oval(x - PIECE_R//2, y - PIECE_R//2,
                                   x + PIECE_R//4, y + PIECE_R//4,
                                   fill="#444", outline="")
                else:
                    cv.create_oval(x - PIECE_R, y - PIECE_R, x + PIECE_R, y + PIECE_R,
                                   fill="#f8f8f8", outline="#aaa", width=1)
                    cv.create_oval(x - PIECE_R//2, y - PIECE_R//2,
                                   x + PIECE_R//4, y + PIECE_R//4,
                                   fill="#ffffff", outline="")

        if self.last_move:
            r, c = self.last_move
            x = MARGIN + c * CELL_SIZE
            y = MARGIN + r * CELL_SIZE
            color = "#fff" if self.board[r][c] == BLACK else "#f00"
            s = 5
            cv.create_line(x - s, y, x + s, y, fill=color, width=2)
            cv.create_line(x, y - s, x, y + s, fill=color, width=2)

    # ── 状态更新 ──

    def _update_indicator(self):
        cv = self.indicator_cv
        cv.delete("all")
        w, h = 30, 30
        if not self.connected:
            cv.create_oval(2, 2, w - 2, h - 2, fill="#ccc", outline="#aaa")
            self.indicator_label.config(text="未连接")
        elif self.game_over:
            cv.create_oval(2, 2, w - 2, h - 2, fill="#ccc", outline="#aaa")
            self.indicator_label.config(text="游戏结束")
        elif self.my_turn:
            c = "#1a1a1a" if self.my_color == BLACK else "#f8f8f8"
            o = "#333" if self.my_color == BLACK else "#aaa"
            cv.create_oval(2, 2, w - 2, h - 2, fill=c, outline=o, width=2)
            self.indicator_label.config(text="你的回合")
        else:
            c = "#1a1a1a" if self.current_player == BLACK else "#f8f8f8"
            o = "#333" if self.current_player == BLACK else "#aaa"
            cv.create_oval(2, 2, w - 2, h - 2, fill=c, outline=o, width=2)
            self.indicator_label.config(text="等待对方走棋...")

    def _log(self, msg):
        self.log_text.config(state=tk.NORMAL)
        self.log_text.insert(tk.END, msg + "\n")
        self.log_text.see(tk.END)
        self.log_text.config(state=tk.DISABLED)

    def _set_status(self, msg):
        self.status_var.set(msg)

    # ═══════════════════  鼠标交互  ═══════════════════

    def _on_click(self, event):
        if not self.my_turn or self.game_over or not self.connected:
            return
        col = round((event.x - MARGIN) / CELL_SIZE)
        row = round((event.y - MARGIN) / CELL_SIZE)
        if 0 <= row < BOARD_SIZE and 0 <= col < BOARD_SIZE and self.board[row][col] == EMPTY:
            if not self._first_move_made:
                self._first_move_made = True
                self.btn_swap.config(state=tk.DISABLED)
            self._make_move(row, col)

    def _make_move(self, r, c):
        self.board[r][c] = self.current_player
        self.last_move = (r, c)
        self.my_turn = False
        self._draw_board()
        self._update_indicator()

        if self._check_win(r, c, self.current_player):
            self.game_over = True
            win = (self.my_color == self.current_player)
            self._set_status("🎉 你赢了!" if win else "😞 你输了!")
            self._log(f"游戏结束: {'你赢了!' if win else '你输了!'}")
            self.btn_resign.config(state=tk.DISABLED)
            self.btn_restart.config(state=tk.NORMAL)
            self._show_result(win)
        elif self._is_board_full():
            self.game_over = True
            self._set_status("🤝 平局!")
            self._log("平局!")
            self.btn_resign.config(state=tk.DISABLED)
            self.btn_restart.config(state=tk.NORMAL)
            self._show_result(None)
        else:
            self.current_player = 3 - self.current_player
            self._set_status("等待对方走棋...")
            self._log(f"你下了 ({r},{c})")
            self._update_indicator()

        self._send(json.dumps({"type": MSG_MOVE, "row": r, "col": c}))

    def _check_win(self, r, c, player):
        for dr, dc in [(1,0), (0,1), (1,1), (1,-1)]:
            count = 1
            nr, nc = r + dr, c + dc
            while 0 <= nr < BOARD_SIZE and 0 <= nc < BOARD_SIZE and self.board[nr][nc] == player:
                count += 1
                nr += dr
                nc += dc
            nr, nc = r - dr, c - dc
            while 0 <= nr < BOARD_SIZE and 0 <= nc < BOARD_SIZE and self.board[nr][nc] == player:
                count += 1
                nr -= dr
                nc -= dc
            if count >= 5:
                return True
        return False

    def _is_board_full(self):
        return all(self.board[r][c] != EMPTY
                   for r in range(BOARD_SIZE) for c in range(BOARD_SIZE))

    def _show_result(self, is_win):
        if self._result_shown:
            return
        self._result_shown = True
        if is_win is None:
            popup_result(self.root, "棋盘已满，双方平局!", None)
        elif is_win:
            popup_result(self.root, "五子连珠，恭喜你取得胜利!", True)
        else:
            popup_result(self.root, "对方五子连珠，再接再厉!", False)

    # ═══════════════════  网络  ═══════════════════

    def _get_sock(self):
        return self.conn if self.conn else self.client_sock

    def _send(self, msg: str):
        sock = self._get_sock()
        if sock:
            try:
                sock.sendall((msg + "\n").encode("utf-8"))
            except OSError:
                self._handle_disconnect()

    # ── 创建房间 ──

    def _create_room(self):
        if self.connected:
            popup_info(self.root, "已连接，请先断开")
            return

        def on_input(vals):
            port_str = vals[0]
            try:
                port = int(port_str)
                if not (1024 <= port <= 65535):
                    raise ValueError
            except ValueError:
                popup_error(self.root, "端口范围: 1024-65535")
                return
            self._do_create(port)

        InputPopup.create_room(self.root, on_input)

    def _do_create(self, port):
        try:
            self.server_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.server_sock.bind(("0.0.0.0", port))
            self.server_sock.listen(1)
            self.server_sock.settimeout(0.3)
            self.is_server = True
        except OSError as e:
            popup_error(self.root, f"端口 {port} 已被占用:\n{e}")
            self.server_sock = None
            return

        self.btn_create.config(state=tk.DISABLED)
        self.btn_join.config(state=tk.DISABLED)
        self._set_status(f"📡 等待连接... 端口: {port}")
        self._log(f"创建房间，监听端口 {port}，等待对手...")
        popup_info(self.root, f"房间已创建，端口 {port}\n等待对方连接...")

        threading.Thread(target=self._accept_loop, daemon=True).start()

    def _accept_loop(self):
        while self.running:
            try:
                conn, addr = self.server_sock.accept()
                conn.settimeout(None)
                self.conn = conn
                self.root.after(0, self._on_connected, addr)
                return
            except socket.timeout:
                continue
            except OSError:
                return

    # ── 加入房间 ──

    def _join_room(self):
        if self.connected:
            popup_info(self.root, "已连接，请先断开")
            return

        def on_input(vals):
            ip, port_str = vals[0], vals[1]
            try:
                port = int(port_str)
                if not (1024 <= port <= 65535):
                    raise ValueError
            except ValueError:
                popup_error(self.root, "端口范围: 1024-65535")
                return
            self._do_join(ip, port)

        InputPopup.join_room(self.root, on_input)

    def _do_join(self, ip, port):
        self._set_status(f"🔄 正在连接 {ip}:{port} ...")
        self._log(f"尝试连接 {ip}:{port}...")
        self.btn_create.config(state=tk.DISABLED)
        self.btn_join.config(state=tk.DISABLED)

        threading.Thread(target=self._do_connect, args=(ip, port), daemon=True).start()

    def _do_connect(self, ip, port):
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(5)
            sock.connect((ip, port))
            sock.settimeout(None)
            self.client_sock = sock
            self.is_server = False
            self.root.after(0, self._on_connected, (ip, port))
        except (OSError, socket.timeout) as e:
            self.root.after(0, self._on_connect_fail, ip, port, str(e))

    def _on_connect_fail(self, ip, port, err):
        self.client_sock = None
        self.btn_create.config(state=tk.NORMAL)
        self.btn_join.config(state=tk.NORMAL)
        self._set_status("⏳ 连接失败")
        self._log(f"连接 {ip}:{port} 失败: {err}")
        popup_error(self.root, f"无法连接 {ip}:{port}\n{err}")

    # ── 连接建立 ──

    def _on_connected(self, addr):
        self.connected = True
        self._result_shown = False
        self._first_move_made = False

        if self.is_server:
            self.my_color = BLACK
            self.my_turn = True
            self.current_player = BLACK
            self._send(json.dumps({"type": MSG_READY, "color": WHITE}))
        else:
            self.my_color = WHITE
            self.my_turn = False
            self.current_player = BLACK

        color_name = "黑棋" if self.my_color == BLACK else "白棋"
        self._set_status(f"游戏开始! 你是{color_name}" +
                         (" (先手)" if self.my_turn else " (后手)"))
        self._log(f"✅ 已连接: {addr[0]}:{addr[1]}")
        self._log(f"你是{color_name}{'，先手' if self.my_turn else '，后手'}")
        self._log("游戏开始!")
        self.btn_swap.config(state=tk.NORMAL)
        self.btn_resign.config(state=tk.NORMAL)
        self.btn_restart.config(state=tk.DISABLED)
        self._draw_board()
        self._update_indicator()

        popup_info(self.root, f"对手已加入!\n\n你是 {color_name}\n"
                   f"{'你先手，点击棋盘落子!' if self.my_turn else '你后手，等待对方走棋...'}")

        threading.Thread(target=self._recv_loop, daemon=True).start()

    # ── 接收消息 ──

    def _recv_loop(self):
        buf = ""
        while self.running and self.connected:
            try:
                sock = self._get_sock()
                if sock is None:
                    break
                data = sock.recv(4096).decode("utf-8")
                if not data:
                    break
                buf += data
                while "\n" in buf:
                    line, buf = buf.split("\n", 1)
                    line = line.strip()
                    if line:
                        self.root.after(0, self._handle_msg, line)
            except socket.timeout:
                continue
            except OSError:
                break
        if self.running:
            self.root.after(0, self._handle_disconnect)

    def _handle_msg(self, line: str):
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            return

        t = msg.get("type")

        if t == MSG_READY:
            pass

        elif t == MSG_MOVE:
            r, c = msg["row"], msg["col"]
            if not (0 <= r < BOARD_SIZE and 0 <= c < BOARD_SIZE):
                return
            if self.board[r][c] != EMPTY or self.game_over:
                return

            # 对方走第一步时也禁用交换按钮
            if not self._first_move_made:
                self._first_move_made = True
                self.btn_swap.config(state=tk.DISABLED)

            self.board[r][c] = self.current_player
            self.last_move = (r, c)
            self._draw_board()

            if self._check_win(r, c, self.current_player):
                self.game_over = True
                win = (self.my_color == self.current_player)
                self._set_status("🎉 你赢了!" if win else "😞 你输了!")
                self._log(f"游戏结束: {'你赢了!' if win else '你输了!'}")
                self.btn_resign.config(state=tk.DISABLED)
                self.btn_restart.config(state=tk.NORMAL)
                self._show_result(win)
            elif self._is_board_full():
                self.game_over = True
                self._set_status("🤝 平局!")
                self._log("平局!")
                self.btn_resign.config(state=tk.DISABLED)
                self.btn_restart.config(state=tk.NORMAL)
                self._show_result(None)
            else:
                self.current_player = 3 - self.current_player
                self.my_turn = (self.current_player == self.my_color)
                if self.my_turn:
                    self._set_status("你的回合")
                else:
                    self._set_status("等待对方走棋...")
                self._log(f"对方下了 ({r},{c})")
            self._update_indicator()

        elif t == MSG_RESIGN:
            self.game_over = True
            self._set_status("🏆 对方认输，你赢了!")
            self._log("对方认输!")
            self.btn_resign.config(state=tk.DISABLED)
            self.btn_restart.config(state=tk.NORMAL)
            self._update_indicator()
            popup_result(self.root, "对方认输，恭喜你取得胜利!", True)

        # ── 交换黑白 ──

        elif t == MSG_SWAP:
            if self.swap_pending or self._first_move_made:
                return
            self.swap_pending = True
            def on_confirm(ok):
                if ok:
                    self._send(json.dumps({"type": MSG_SWAP_OK}))
                    self._do_swap()
                else:
                    self._send(json.dumps({"type": MSG_SWAP_NO}))
                    self.swap_pending = False
                    self._log("你拒绝了交换黑白")
            popup_confirm(self.root, "对方请求交换黑白\n是否同意?", on_confirm)

        elif t == MSG_SWAP_OK:
            if not self.swap_pending:
                return
            self._do_swap()

        elif t == MSG_SWAP_NO:
            self.swap_pending = False
            self._set_status("对方拒绝了交换黑白")
            self._log("对方拒绝了交换黑白")

        # ── 重新开始 ──

        elif t == MSG_RESTART:
            if self.restart_pending:
                return
            self.restart_pending = True
            def on_confirm(ok):
                if ok:
                    self._send(json.dumps({"type": MSG_RESTART_OK}))
                    self._do_restart()
                else:
                    self._send(json.dumps({"type": MSG_RESTART_NO}))
                    self.restart_pending = False
                    self._log("你拒绝了重新开始")
            popup_confirm(self.root, "对方请求重新开始\n是否同意?", on_confirm)

        elif t == MSG_RESTART_OK:
            if not self.restart_pending:
                return
            self._do_restart()

        elif t == MSG_RESTART_NO:
            self.restart_pending = False
            self._set_status("对方拒绝了重新开始")
            self._log("对方拒绝了重新开始")

        elif t == MSG_DISCONNECT:
            self._handle_disconnect()

    # ═══════════════════  操作  ═══════════════════

    # ── 交换黑白 ──

    def _request_swap(self):
        """请求交换黑白（开局前可用）"""
        if not self.connected or self.game_over or self._first_move_made or self.swap_pending:
            return
        self.swap_pending = True
        self._send(json.dumps({"type": MSG_SWAP}))
        self._set_status("等待对方同意交换黑白...")
        self._log("已请求交换黑白，等待对方回应...")

    def _do_swap(self):
        """执行交换黑白"""
        self.my_color = 3 - self.my_color          # BLACK ↔ WHITE
        self.current_player = BLACK                # 黑棋始终先手
        self.my_turn = (self.my_color == BLACK)
        self.swap_pending = False

        color_name = "黑棋" if self.my_color == BLACK else "白棋"
        self._set_status(f"黑白已交换! 你是{color_name}" +
                         (" (先手)" if self.my_turn else " (后手)"))
        self._log(f"黑白已交换! 你现在是{color_name}"
                  f"{'，先手' if self.my_turn else '，后手'}")
        self._draw_board()
        self._update_indicator()

    # ── 认输 ──

    def _resign(self):
        if not self.connected or self.game_over:
            return
        self.game_over = True
        self._set_status("🏳️ 你认输了")
        self._log("你认输了")
        self.btn_swap.config(state=tk.DISABLED)
        self.btn_resign.config(state=tk.DISABLED)
        self.btn_restart.config(state=tk.NORMAL)
        self._update_indicator()
        self._send(json.dumps({"type": MSG_RESIGN}))
        popup_result(self.root, "你选择了认输\n下次加油!", False)

    # ── 重新开始 ──

    def _request_restart(self):
        if not self.connected or self.restart_pending:
            return
        self.restart_pending = True
        self._send(json.dumps({"type": MSG_RESTART}))
        self._set_status("等待对方同意重新开始...")
        self._log("已请求重新开始，等待对方回应...")

    def _do_restart(self):
        self.board = [[EMPTY] * BOARD_SIZE for _ in range(BOARD_SIZE)]
        self.current_player = BLACK
        self.game_over = False
        self.restart_pending = False
        self.swap_pending = False
        self.last_move = None
        self._result_shown = False
        self._first_move_made = False
        self.my_turn = (self.my_color == BLACK)

        self._draw_board()
        turn_name = "黑棋" if self.my_color == BLACK else "白棋"
        self._set_status("游戏重新开始! 你的回合" if self.my_turn
                         else "游戏重新开始! 等待对方...")
        self._log(f"游戏重新开始! 你是{turn_name}"
                  f"{'(先手)' if self.my_turn else '(后手)'}")
        self.btn_swap.config(state=tk.NORMAL)
        self.btn_resign.config(state=tk.NORMAL)
        self.btn_restart.config(state=tk.DISABLED)
        self._update_indicator()

    # ── 断连 ──

    def _handle_disconnect(self):
        if not self.connected:
            return
        self.connected = False
        self.game_over = True
        self._set_status("💔 对方已断开连接")
        self._log("对方已断开连接")
        popup_info(self.root, "对方已断开连接\n可重新创建或加入房间")
        self.btn_create.config(state=tk.NORMAL)
        self.btn_join.config(state=tk.NORMAL)
        self.btn_swap.config(state=tk.DISABLED)
        self.btn_resign.config(state=tk.DISABLED)
        self.btn_restart.config(state=tk.DISABLED)
        self._update_indicator()

    # ── 退出 ──

    def close(self):
        self.running = False
        # 先关闭弹窗释放 grab，防止弹窗拦截主窗口关闭事件
        Popup.close_existing()
        if self.connected:
            self._send(json.dumps({"type": MSG_DISCONNECT}))
        for s in (self.conn, self.client_sock, self.server_sock):
            if s:
                try:
                    s.close()
                except OSError:
                    pass


# ═════════════════════════  入口  ═════════════════════════

if __name__ == "__main__":
    root = tk.Tk()
    app = Gomoku(root)
    root.protocol("WM_DELETE_WINDOW", lambda: (app.close(), root.destroy()))
    root.mainloop()
