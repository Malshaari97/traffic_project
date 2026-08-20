#!/usr/bin/env python3
"""
gui_launcher.py
================
Graphical User Interface Control Panel & Launcher for the
Real-Time Traffic Congestion Detection System.

Allows setting up the virtual environment, choosing source inputs,
enabling/disabling SUMO & ESP32 integrations, running quick presets,
and reading live logs from the running system.
"""

import os
import sys
import subprocess
import threading
import queue
import signal
import time
import tkinter as tk
from tkinter import ttk, messagebox
from tkinter import scrolledtext

# ──────────────────────────────────────────────────────────────────────────────
# COLOR SYSTEM & PALETTE (Modern Slate/Indigo Dark Mode)
# ──────────────────────────────────────────────────────────────────────────────
BG_COLOR       = "#0f172a"  # Slate 900
PANEL_COLOR    = "#1e293b"  # Slate 800
BORDER_COLOR   = "#334155"  # Slate 700
TEXT_MAIN      = "#f8fafc"  # Slate 50
TEXT_MUTED     = "#94a3b8"  # Slate 400
ACCENT_BLUE    = "#3b82f6"  # Blue 500
ACCENT_HOVER   = "#2563eb"  # Blue 600
SUCCESS_GREEN  = "#10b981"  # Emerald 500
WARNING_AMBER  = "#f59e0b"  # Amber 500
DANGER_RED     = "#ef4444"  # Red 500
TERM_BG        = "#020617"  # Slate 950 (Blackish)
TERM_FG        = "#10b981"  # Emerald 500 (Retro Green console)

class TrafficLauncherGUI:
    def __init__(self, root):
        self.root = root
        self.root.title("Traffic Monitor - Control Panel")
        self.root.geometry("1020x680")
        self.root.configure(bg=BG_COLOR)
        self.root.resizable(True, True)

        # Set default font
        self.font_title = ("Segoe UI", 16, "bold")
        self.font_section = ("Segoe UI", 11, "bold")
        self.font_body = ("Segoe UI", 9)
        self.font_mono = ("Consolas", 9)

        # State Variables
        self.running_process = None
        self.log_queue = queue.Queue()
        self.project_dir = os.path.dirname(os.path.abspath(__file__))

        # Control Variables
        self.var_source = tk.StringVar(value="file")
        self.var_video_path = tk.StringVar(value="videos/traffic.mp4")
        self.var_esp32_url = tk.StringVar(value="http://192.168.1.100:81/stream")
        self.var_sumo_enabled = tk.BooleanVar(value=False)
        self.var_esp32_enabled = tk.BooleanVar(value=False)
        self.var_log_level = tk.StringVar(value="INFO")
        self.var_headless = tk.BooleanVar(value=False)

        # Apply modern styling
        self._setup_styles()
        
        # Build UI layout
        self._build_ui()

        # Start log polling
        self._poll_log_queue()

        # Check venv status
        self.check_venv_status()

    def _setup_styles(self):
        """Configure ttk styles to match the dark theme."""
        style = ttk.Style()
        style.theme_use("clam")
        
        # Configure frames
        style.configure(".", background=BG_COLOR, foreground=TEXT_MAIN)
        style.configure("TFrame", background=BG_COLOR)
        style.configure("Panel.TFrame", background=PANEL_COLOR, borderwidth=1, relief="flat")
        
        # Configure Notebook / Tabs
        style.configure("TNotebook", background=BG_COLOR, borderwidth=0)
        style.configure("TNotebook.Tab", background=PANEL_COLOR, foreground=TEXT_MUTED, borderwidth=0, padding=(12, 6))
        style.map("TNotebook.Tab", background=[("selected", ACCENT_BLUE)], foreground=[("selected", TEXT_MAIN)])

        # Configure Checkbuttons
        style.configure("TCheckbutton", background=PANEL_COLOR, foreground=TEXT_MAIN, font=self.font_body)
        style.map("TCheckbutton", background=[("active", PANEL_COLOR)], foreground=[("active", TEXT_MAIN)])

        # Configure Radiobuttons
        style.configure("TRadiobutton", background=PANEL_COLOR, foreground=TEXT_MAIN, font=self.font_body)
        style.map("TRadiobutton", background=[("active", PANEL_COLOR)], foreground=[("active", TEXT_MAIN)])

        # Configure Labels
        style.configure("TLabel", background=BG_COLOR, foreground=TEXT_MAIN, font=self.font_body)
        style.configure("Panel.TLabel", background=PANEL_COLOR, foreground=TEXT_MAIN, font=self.font_body)
        style.configure("Header.TLabel", background=PANEL_COLOR, foreground=ACCENT_BLUE, font=self.font_section)
        
        # Configure Combobox
        style.configure("TCombobox", fieldbackground=BG_COLOR, background=PANEL_COLOR, foreground=TEXT_MAIN)
        style.map("TCombobox", fieldbackground=[("readonly", TERM_BG)], foreground=[("readonly", TEXT_MAIN)])

    def _build_ui(self):
        """Create main visual grid."""
        # Top Header Banner
        self.header_frame = tk.Frame(self.root, bg=PANEL_COLOR, height=70, bd=0, highlightthickness=0)
        self.header_frame.pack(fill="x", side="top")
        
        title_label = tk.Label(
            self.header_frame, 
            text="🚦 REAL-TIME TRAFFIC MONITOR", 
            font=self.font_title, 
            bg=PANEL_COLOR, 
            fg=ACCENT_BLUE
        )
        title_label.pack(side="left", padx=20, pady=10)

        subtitle_label = tk.Label(
            self.header_frame, 
            text="Control Panel & Launcher", 
            font=("Segoe UI", 10, "italic"), 
            bg=PANEL_COLOR, 
            fg=TEXT_MUTED
        )
        subtitle_label.pack(side="left", pady=18)

        # Environment Status indicator (top right)
        self.venv_status_label = tk.Label(
            self.header_frame,
            text="venv Status: Checking...",
            font=("Segoe UI", 9, "bold"),
            bg=PANEL_COLOR,
            fg=WARNING_AMBER,
            padx=10,
            pady=4,
            bd=1,
            relief="groove"
        )
        self.venv_status_label.pack(side="right", padx=20, pady=18)

        # Main Workspace splitting Left (Controls) and Right (Terminal Output)
        workspace = tk.Frame(self.root, bg=BG_COLOR)
        workspace.pack(fill="both", expand=True, padx=12, pady=12)

        # Left Column - Control settings
        left_col = tk.Frame(workspace, bg=BG_COLOR, width=420)
        left_col.pack(side="left", fill="both", expand=False, padx=10)
        left_col.pack_propagate(False)

        # Right Column - Console Log
        right_col = tk.Frame(workspace, bg=BG_COLOR)
        right_col.pack(side="right", fill="both", expand=True)

        # Setup Components
        self._build_left_panel(left_col)
        self._build_right_panel(right_col)

    def _build_left_panel(self, parent):
        """Build sidebar configuration menus inside panel frames."""
        # 1. Environment Setup Card
        setup_card = tk.LabelFrame(
            parent, 
            text=" 🛠️ Environment Setup ", 
            bg=PANEL_COLOR, 
            fg=TEXT_MAIN, 
            font=self.font_section,
            bd=1,
            relief="solid",
            padx=10,
            pady=10
        )
        setup_card.pack(fill="x", pady=(0, 10))

        setup_desc = tk.Label(
            setup_card, 
            text="Install dependencies, upgrade pip, download YOLOv8 models, and create folder structure.",
            fg=TEXT_MUTED, 
            bg=PANEL_COLOR,
            wraplength=380,
            justify="left",
            font=self.font_body
        )
        setup_desc.pack(anchor="w", pady=(0, 8))

        self.btn_setup = tk.Button(
            setup_card,
            text="Install Virtual Environment & Requirements",
            bg=SUCCESS_GREEN,
            fg=BG_COLOR,
            activebackground="#059669",
            activeforeground=TEXT_MAIN,
            font=("Segoe UI", 10, "bold"),
            bd=0,
            cursor="hand2",
            padx=12,
            pady=6,
            command=self.run_environment_setup
        )
        self.btn_setup.pack(fill="x", pady=2)

        # 2. Configuration Options Card
        cfg_card = tk.LabelFrame(
            parent, 
            text=" ⚙️ System Configuration ", 
            bg=PANEL_COLOR, 
            fg=TEXT_MAIN, 
            font=self.font_section,
            bd=1,
            relief="solid",
            padx=10,
            pady=10
        )
        cfg_card.pack(fill="both", expand=True, pady=(0, 10))

        # A. Video Source Select
        tk.Label(cfg_card, text="Video Source Mode:", bg=PANEL_COLOR, fg=TEXT_MAIN, font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(0, 4))
        
        src_frame = tk.Frame(cfg_card, bg=PANEL_COLOR)
        src_frame.pack(fill="x", pady=(0, 8))
        
        ttk.Radiobutton(src_frame, text="File Mode", variable=self.var_source, value="file", command=self._toggle_source_inputs).pack(side="left", padx=(0, 15))
        ttk.Radiobutton(src_frame, text="Webcam", variable=self.var_source, value="webcam", command=self._toggle_source_inputs).pack(side="left", padx=15)
        ttk.Radiobutton(src_frame, text="ESP32-CAM", variable=self.var_source, value="esp32", command=self._toggle_source_inputs).pack(side="left", padx=15)

        # Input field for video file / ESP32 stream URL
        self.source_input_frame = tk.Frame(cfg_card, bg=PANEL_COLOR)
        self.source_input_frame.pack(fill="x", pady=(0, 12))

        self.lbl_src_input = tk.Label(self.source_input_frame, text="Video Path:", bg=PANEL_COLOR, fg=TEXT_MUTED, font=self.font_body)
        self.lbl_src_input.pack(side="left", padx=(0, 5))
        
        self.entry_src_input = tk.Entry(
            self.source_input_frame, 
            textvariable=self.var_video_path,
            bg=BG_COLOR, 
            fg=TEXT_MAIN, 
            insertbackground=TEXT_MAIN,
            bd=1, 
            relief="solid"
        )
        self.entry_src_input.pack(side="left", fill="x", expand=True)

        # B. Integration Flags
        tk.Label(cfg_card, text="Integrations:", bg=PANEL_COLOR, fg=TEXT_MAIN, font=("Segoe UI", 9, "bold")).pack(anchor="w", pady=(4, 4))
        
        ttk.Checkbutton(cfg_card, text="Enable SUMO Traffic Simulation", variable=self.var_sumo_enabled).pack(anchor="w", pady=2)
        ttk.Checkbutton(cfg_card, text="Enable ESP32 LED Transmitter", variable=self.var_esp32_enabled).pack(anchor="w", pady=2)
        ttk.Checkbutton(cfg_card, text="Headless Mode (No video window)", variable=self.var_headless).pack(anchor="w", pady=2)

        # C. Logging Options
        log_frame = tk.Frame(cfg_card, bg=PANEL_COLOR)
        log_frame.pack(fill="x", pady=(10, 0))
        
        tk.Label(log_frame, text="Log Level:", bg=PANEL_COLOR, fg=TEXT_MAIN, font=("Segoe UI", 9, "bold")).pack(side="left", padx=(0, 10))
        
        combo_log = ttk.Combobox(log_frame, textvariable=self.var_log_level, values=["DEBUG", "INFO", "WARNING", "ERROR"], state="readonly", width=12)
        combo_log.pack(side="left")

        # 3. Quick Actions Card
        actions_card = tk.LabelFrame(
            parent, 
            text=" 🚀 Launch Control ", 
            bg=PANEL_COLOR, 
            fg=TEXT_MAIN, 
            font=self.font_section,
            bd=1,
            relief="solid",
            padx=10,
            pady=10
        )
        actions_card.pack(fill="x", side="bottom")

        # Quick Demo Button
        self.btn_demo = tk.Button(
            actions_card,
            text="✨ Run Demo (Detection Only)",
            bg=WARNING_AMBER,
            fg=BG_COLOR,
            activebackground="#d97706",
            activeforeground=TEXT_MAIN,
            font=("Segoe UI", 10, "bold"),
            bd=0,
            cursor="hand2",
            padx=10,
            pady=6,
            command=self.run_demo_preset
        )
        self.btn_demo.pack(fill="x", pady=(0, 6))

        # Launch Configured Button
        self.btn_launch = tk.Button(
            actions_card,
            text="🚀 Launch Configured System",
            bg=ACCENT_BLUE,
            fg=TEXT_MAIN,
            activebackground=ACCENT_HOVER,
            font=("Segoe UI", 10, "bold"),
            bd=0,
            cursor="hand2",
            padx=10,
            pady=6,
            command=self.launch_configured_system
        )
        self.btn_launch.pack(fill="x", pady=2)

        # Stop Button
        self.btn_stop = tk.Button(
            actions_card,
            text="🛑 Stop Running System",
            bg=DANGER_RED,
            fg=TEXT_MAIN,
            activebackground="#dc2626",
            font=("Segoe UI", 10, "bold"),
            bd=0,
            cursor="hand2",
            padx=10,
            pady=6,
            state="disabled",
            command=self.stop_running_system
        )
        self.btn_stop.pack(fill="x", pady=(6, 0))

    def _build_right_panel(self, parent):
        """Build text widget displaying logs."""
        tk.Label(
            parent, 
            text="💻 System Logs Output", 
            font=self.font_section, 
            bg=BG_COLOR, 
            fg=TEXT_MAIN
        ).pack(anchor="w", pady=(0, 6))

        self.terminal = scrolledtext.ScrolledText(
            parent,
            bg=TERM_BG,
            fg=TERM_FG,
            insertbackground="white",
            font=self.font_mono,
            bd=1,
            relief="solid",
            padx=8,
            pady=8
        )
        self.terminal.pack(fill="both", expand=True)
        self.terminal.insert(tk.END, "Traffic Monitor Dashboard Ready.\n")
        self.terminal.insert(tk.END, "----------------------------------------\n")
        self.terminal.configure(state="disabled")

    def _toggle_source_inputs(self):
        """Update label and entry binding when source changes."""
        mode = self.var_source.get()
        if mode == "file":
            self.lbl_src_input.configure(text="Video Path:")
            self.entry_src_input.configure(state="normal")
            self.var_video_path.set("videos/traffic.mp4")
            self.entry_src_input.configure(textvariable=self.var_video_path)
        elif mode == "esp32":
            self.lbl_src_input.configure(text="Stream URL:")
            self.entry_src_input.configure(state="normal")
            self.var_esp32_url.set("http://192.168.1.100:81/stream")
            self.entry_src_input.configure(textvariable=self.var_esp32_url)
        else: # webcam
            self.lbl_src_input.configure(text="Webcam ID:")
            self.entry_src_input.configure(state="disabled")

    def check_venv_status(self) -> bool:
        """Check if virtual environment exists and is healthy."""
        venv_python = os.path.join(self.project_dir, "venv", "Scripts", "python.exe")
        if os.path.exists(venv_python):
            self.venv_status_label.configure(
                text="venv Status: Ready (Active)",
                fg=SUCCESS_GREEN
            )
            return True
        else:
            self.venv_status_label.configure(
                text="venv Status: Not Setup",
                fg=WARNING_AMBER
            )
            return False

    def write_to_terminal(self, message: str):
        """Print thread-safe log message to terminal widget."""
        self.terminal.configure(state="normal")
        self.terminal.insert(tk.END, message)
        self.terminal.see(tk.END)
        self.terminal.configure(state="disabled")

    def _poll_log_queue(self):
        """Check log queue and print to terminal."""
        while not self.log_queue.empty():
            msg = self.log_queue.get_nowait()
            self.write_to_terminal(msg)
        self.root.after(100, self._poll_log_queue)

    def _run_subprocess_async(self, cmd, label: str):
        """Start subprocess and read lines in a background thread."""
        def worker():
            self.write_to_terminal(f"\n>>> Running Command: {' '.join(cmd)}\n")
            try:
                self.running_process = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1,
                    shell=True,
                    cwd=self.project_dir
                )
                
                # Update button states
                self.root.after(0, self._update_ui_process_started)
                
                # Stream logs
                for line in iter(self.running_process.stdout.readline, ''):
                    self.log_queue.put(line)
                
                self.running_process.stdout.close()
                return_code = self.running_process.wait()
                
                self.log_queue.put(f"\n>>> Process finished with exit code {return_code}\n")
            except Exception as e:
                self.log_queue.put(f"\n>>> Process failed to start: {str(e)}\n")
            finally:
                self.running_process = None
                self.root.after(0, self._update_ui_process_stopped)
                self.root.after(0, self.check_venv_status)

        threading.Thread(target=worker, daemon=True).start()

    def _update_ui_process_started(self):
        self.btn_setup.configure(state="disabled")
        self.btn_demo.configure(state="disabled")
        self.btn_launch.configure(state="disabled")
        self.btn_stop.configure(state="normal")

    def _update_ui_process_stopped(self):
        self.btn_setup.configure(state="normal")
        self.btn_demo.configure(state="normal")
        self.btn_launch.configure(state="normal")
        self.btn_stop.configure(state="disabled")

    def run_environment_setup(self):
        """Triggers environment installation bat file."""
        if messagebox.askyesno("Setup Environment", "Do you want to run setup_windows.bat?\nThis will create a virtual environment, upgrade pip, and install all libraries. This might take a couple of minutes."):
            self._run_subprocess_async(["setup_windows.bat"], "Setup Environment")

    def run_demo_preset(self):
        """Quick launch of demo configuration."""
        python_bin = self._get_python_executable()
        cmd = [
            python_bin, 
            "main.py", 
            "--source", "file", 
            "--no-sumo", 
            "--no-esp32", 
            "--log-level", "INFO"
        ]
        self._run_subprocess_async(cmd, "Quick Demo")

    def launch_configured_system(self):
        """Read states and compile main.py parameters to execute."""
        python_bin = self._get_python_executable()
        cmd = [python_bin, "main.py"]

        # 1. Video source args
        mode = self.var_source.get()
        cmd += ["--source", mode]
        if mode == "file":
            cmd += ["--video", self.var_video_path.get()]
        elif mode == "esp32":
            cmd += ["--esp32-url", self.var_esp32_url.get()]

        # 2. Integrations
        if not self.var_sumo_enabled.get():
            cmd.append("--no-sumo")
        if not self.var_esp32_enabled.get():
            cmd.append("--no-esp32")
        if self.var_headless.get():
            cmd.append("--headless")

        # 3. Log level
        cmd += ["--log-level", self.var_log_level.get()]

        self._run_subprocess_async(cmd, "Configured Run")

    def stop_running_system(self):
        """Sends kill commands to sub processes and cleans up SUMO processes."""
        if self.running_process:
            self.write_to_terminal("\n🛑 Requesting process termination...\n")
            try:
                # Terminate main process
                self.running_process.terminate()
                # Run taskkill as fallback to clean up residual windows processes
                time.sleep(0.5)
                if self.running_process.poll() is None:
                    self.running_process.kill()
                
                # Cleanup residual sumo if SUMO was running
                subprocess.run("taskkill /F /IM sumo.exe >nul 2>&1", shell=True)
                subprocess.run("taskkill /F /IM sumo-gui.exe >nul 2>&1", shell=True)
                
                self.write_to_terminal("✅ Stopped successfully.\n")
            except Exception as e:
                self.write_to_terminal(f"❌ Error during stop: {str(e)}\n")
        else:
            self.write_to_terminal("No process currently running.\n")

    def _get_python_executable(self) -> str:
        """Locates project venv python or returns system fallback."""
        venv_python = os.path.join(self.project_dir, "venv", "Scripts", "python.exe")
        if os.path.exists(venv_python):
            return venv_python
        else:
            self.write_to_terminal("[WARN] Virtual environment not found. Running with default system python.\n")
            return "python"

if __name__ == "__main__":
    root = tk.Tk()
    app = TrafficLauncherGUI(root)
    
    # Graceful exit hook if launcher window is closed
    def on_closing():
        if app.running_process:
            if messagebox.askyesno("Exit Control Panel", "A traffic monitoring process is still running. Do you want to stop it and exit?"):
                app.stop_running_system()
                root.destroy()
        else:
            root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_closing)
    root.mainloop()
