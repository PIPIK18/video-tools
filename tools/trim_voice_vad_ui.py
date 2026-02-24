import subprocess
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk


class TrimVoiceVadUI:
    def __init__(self, root):
        self.root = root
        self.root.title("Trim Voice (VAD)")
        self.root.geometry("800x580")

        self.script_path = Path(__file__).with_name("trim_voice_vad.py")
        self.proc = None

        self.input_var = tk.StringVar()
        self.output_var = tk.StringVar()
        self.vad_mode_var = tk.StringVar(value="2")
        self.frame_ms_var = tk.StringVar(value="30")
        self.min_voice_var = tk.StringVar(value="0.8")
        self.merge_gap_var = tk.StringVar(value="0.25")
        self.window_ms_var = tk.StringVar(value="300")
        self.start_ratio_var = tk.StringVar(value="0.90")
        self.end_ratio_var = tk.StringVar(value="0.90")
        self.pre_roll_var = tk.StringVar(value="0.35")
        self.post_roll_var = tk.StringVar(value="0.60")
        self.detect_filter_var = tk.StringVar(value="highpass=f=120,lowpass=f=3400,afftdn=nf=-20")
        self.output_audio_filter_var = tk.StringVar(value="")
        self.strict_var = tk.BooleanVar(value=True)

        self._build_ui()

    def _build_ui(self):
        pad = {"padx": 8, "pady": 6}
        frame = ttk.Frame(self.root)
        frame.pack(fill=tk.BOTH, expand=True, padx=12, pady=12)

        ttk.Label(frame, text="Input Video").grid(row=0, column=0, sticky="w", **pad)
        ttk.Entry(frame, textvariable=self.input_var, width=72).grid(
            row=0, column=1, sticky="ew", **pad
        )
        ttk.Button(frame, text="Browse", command=self.browse_input).grid(row=0, column=2, **pad)

        ttk.Label(frame, text="Output Video").grid(row=1, column=0, sticky="w", **pad)
        ttk.Entry(frame, textvariable=self.output_var, width=72).grid(
            row=1, column=1, sticky="ew", **pad
        )
        ttk.Button(frame, text="Browse", command=self.browse_output).grid(row=1, column=2, **pad)

        ttk.Label(frame, text="VAD Mode (0-3)").grid(row=2, column=0, sticky="w", **pad)
        ttk.Combobox(
            frame,
            textvariable=self.vad_mode_var,
            values=["0", "1", "2", "3"],
            state="readonly",
            width=8,
        ).grid(row=2, column=1, sticky="w", **pad)

        ttk.Label(frame, text="Frame (ms)").grid(row=3, column=0, sticky="w", **pad)
        ttk.Combobox(
            frame,
            textvariable=self.frame_ms_var,
            values=["10", "20", "30"],
            state="readonly",
            width=8,
        ).grid(row=3, column=1, sticky="w", **pad)

        ttk.Label(frame, text="Min Voice (sec)").grid(row=4, column=0, sticky="w", **pad)
        ttk.Entry(frame, textvariable=self.min_voice_var, width=12).grid(row=4, column=1, sticky="w", **pad)

        ttk.Label(frame, text="Merge Gap (sec)").grid(row=5, column=0, sticky="w", **pad)
        ttk.Entry(frame, textvariable=self.merge_gap_var, width=12).grid(row=5, column=1, sticky="w", **pad)

        ttk.Label(frame, text="Window (ms)").grid(row=6, column=0, sticky="w", **pad)
        ttk.Entry(frame, textvariable=self.window_ms_var, width=12).grid(row=6, column=1, sticky="w", **pad)

        ttk.Label(frame, text="Start Ratio (0..1)").grid(row=7, column=0, sticky="w", **pad)
        ttk.Entry(frame, textvariable=self.start_ratio_var, width=12).grid(row=7, column=1, sticky="w", **pad)

        ttk.Label(frame, text="End Ratio (0..1)").grid(row=8, column=0, sticky="w", **pad)
        ttk.Entry(frame, textvariable=self.end_ratio_var, width=12).grid(row=8, column=1, sticky="w", **pad)

        ttk.Label(frame, text="Pre-roll (sec)").grid(row=9, column=0, sticky="w", **pad)
        ttk.Entry(frame, textvariable=self.pre_roll_var, width=12).grid(row=9, column=1, sticky="w", **pad)

        ttk.Label(frame, text="Post-roll (sec)").grid(row=10, column=0, sticky="w", **pad)
        ttk.Entry(frame, textvariable=self.post_roll_var, width=12).grid(row=10, column=1, sticky="w", **pad)

        ttk.Label(frame, text="Detect Audio Filter").grid(row=11, column=0, sticky="w", **pad)
        ttk.Entry(frame, textvariable=self.detect_filter_var, width=72).grid(row=11, column=1, columnspan=2, sticky="ew", **pad)

        ttk.Label(frame, text="Output Audio Filter (optional)").grid(row=12, column=0, sticky="w", **pad)
        ttk.Entry(frame, textvariable=self.output_audio_filter_var, width=72).grid(row=12, column=1, columnspan=2, sticky="ew", **pad)

        ttk.Checkbutton(frame, text="Strict anti-noise preset", variable=self.strict_var).grid(
            row=13, column=1, sticky="w", **pad
        )

        tips = "Start with strict mode ON. If quiet speech is missed, set VAD mode to 2 and lower Min Voice."
        ttk.Label(frame, text=tips, wraplength=720).grid(row=14, column=0, columnspan=3, sticky="w", **pad)

        button_row = ttk.Frame(frame)
        button_row.grid(row=15, column=0, columnspan=3, sticky="w", padx=8, pady=8)
        self.run_btn = ttk.Button(button_row, text="Run Voice Trim", command=self.run_trim)
        self.run_btn.pack(side=tk.LEFT, padx=(0, 8))
        self.stop_btn = ttk.Button(button_row, text="Stop", command=self.stop_run, state=tk.DISABLED)
        self.stop_btn.pack(side=tk.LEFT)

        ttk.Label(frame, text="Log").grid(row=16, column=0, sticky="nw", **pad)
        self.log_box = tk.Text(frame, height=18, wrap=tk.WORD)
        self.log_box.grid(row=16, column=1, columnspan=2, sticky="nsew", **pad)

        frame.columnconfigure(1, weight=1)
        frame.rowconfigure(16, weight=1)

    def browse_input(self):
        path = filedialog.askopenfilename(
            title="Select Input Video",
            filetypes=[("Video files", "*.mp4 *.mkv *.mov *.avi"), ("All files", "*.*")],
        )
        if path:
            self.input_var.set(path)
            if not self.output_var.get():
                inp = Path(path)
                self.output_var.set(str(inp.with_name(f"{inp.stem}_voice_trimmed{inp.suffix}")))

    def browse_output(self):
        path = filedialog.asksaveasfilename(
            title="Select Output Video",
            defaultextension=".mp4",
            filetypes=[("Video files", "*.mp4 *.mkv"), ("All files", "*.*")],
        )
        if path:
            self.output_var.set(path)

    def log(self, text):
        self.log_box.insert(tk.END, text + "\n")
        self.log_box.see(tk.END)

    def run_trim(self):
        if self.proc is not None:
            return

        input_path = self.input_var.get().strip()
        output_path = self.output_var.get().strip()
        if not input_path or not output_path:
            messagebox.showerror("Missing path", "Please choose both input and output files.")
            return

        try:
            vad_mode = int(self.vad_mode_var.get().strip())
            frame_ms = int(self.frame_ms_var.get().strip())
            float(self.min_voice_var.get().strip())
            float(self.merge_gap_var.get().strip())
            int(self.window_ms_var.get().strip())
            start_ratio = float(self.start_ratio_var.get().strip())
            end_ratio = float(self.end_ratio_var.get().strip())
            float(self.pre_roll_var.get().strip())
            float(self.post_roll_var.get().strip())
            if vad_mode not in (0, 1, 2, 3):
                raise ValueError
            if frame_ms not in (10, 20, 30):
                raise ValueError
            if not (0.0 <= start_ratio <= 1.0 and 0.0 <= end_ratio <= 1.0):
                raise ValueError
        except ValueError:
            messagebox.showerror(
                "Invalid values",
                "Use valid values. VAD mode 0-3, frame 10/20/30, ratios between 0 and 1.",
            )
            return

        cmd = [
            "python",
            str(self.script_path),
            input_path,
            output_path,
            "--vad_mode",
            self.vad_mode_var.get().strip(),
            "--frame_ms",
            self.frame_ms_var.get().strip(),
            "--min_voice",
            self.min_voice_var.get().strip(),
            "--merge_gap",
            self.merge_gap_var.get().strip(),
            "--window_ms",
            self.window_ms_var.get().strip(),
            "--start_ratio",
            self.start_ratio_var.get().strip(),
            "--end_ratio",
            self.end_ratio_var.get().strip(),
            "--pre_roll",
            self.pre_roll_var.get().strip(),
            "--post_roll",
            self.post_roll_var.get().strip(),
            "--detect_filter",
            self.detect_filter_var.get(),
        ]
        output_audio_filter = self.output_audio_filter_var.get().strip()
        if output_audio_filter:
            cmd.extend(["--output_audio_filter", output_audio_filter])
        if self.strict_var.get():
            cmd.append("--strict")

        self.log_box.delete("1.0", tk.END)
        self.log("Running:\n" + " ".join(cmd) + "\n")
        self.run_btn.config(state=tk.DISABLED)
        self.stop_btn.config(state=tk.NORMAL)

        thread = threading.Thread(target=self._run_process, args=(cmd,), daemon=True)
        thread.start()

    def _run_process(self, cmd):
        try:
            self.proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
            for line in self.proc.stdout:
                self.root.after(0, self.log, line.rstrip())
            code = self.proc.wait()
            if code == 0:
                self.root.after(0, self.log, "\nDone.")
            else:
                self.root.after(0, self.log, f"\nFailed with exit code {code}.")
        except Exception as exc:
            self.root.after(0, self.log, f"\nError: {exc}")
        finally:
            self.proc = None
            self.root.after(0, self.run_btn.config, {"state": tk.NORMAL})
            self.root.after(0, self.stop_btn.config, {"state": tk.DISABLED})

    def stop_run(self):
        if self.proc is not None:
            self.proc.terminate()
            self.log("Stopping process...")


def main():
    root = tk.Tk()
    app = TrimVoiceVadUI(root)
    root.mainloop()


if __name__ == "__main__":
    main()
