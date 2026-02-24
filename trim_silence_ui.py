import subprocess
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk


class TrimSilenceUI:
    def __init__(self, root):
        self.root = root
        self.root.title("Trim Silence")
        self.root.geometry("760x520")

        self.script_path = Path(__file__).with_name("trim_silence.py")

        self.input_var = tk.StringVar()
        self.output_var = tk.StringVar()
        self.noise_var = tk.StringVar(value="-30")
        self.min_silence_var = tk.StringVar(value="0.5")
        self.min_keep_var = tk.StringVar(value="2.0")
        self.pre_roll_var = tk.StringVar(value="0.0")
        self.post_roll_var = tk.StringVar(value="0.0")
        self.reencode_var = tk.BooleanVar(value=True)

        self.proc = None
        self._build_ui()

    def _build_ui(self):
        pad = {"padx": 8, "pady": 6}

        frame = ttk.Frame(self.root)
        frame.pack(fill=tk.BOTH, expand=True, padx=12, pady=12)

        ttk.Label(frame, text="Input Video").grid(row=0, column=0, sticky="w", **pad)
        ttk.Entry(frame, textvariable=self.input_var, width=70).grid(row=0, column=1, sticky="ew", **pad)
        ttk.Button(frame, text="Browse", command=self.browse_input).grid(row=0, column=2, **pad)

        ttk.Label(frame, text="Output Video").grid(row=1, column=0, sticky="w", **pad)
        ttk.Entry(frame, textvariable=self.output_var, width=70).grid(row=1, column=1, sticky="ew", **pad)
        ttk.Button(frame, text="Browse", command=self.browse_output).grid(row=1, column=2, **pad)

        ttk.Label(frame, text="Noise Threshold (dB)").grid(row=2, column=0, sticky="w", **pad)
        ttk.Entry(frame, textvariable=self.noise_var).grid(row=2, column=1, sticky="w", **pad)

        ttk.Label(frame, text="Min Silence (sec)").grid(row=3, column=0, sticky="w", **pad)
        ttk.Entry(frame, textvariable=self.min_silence_var).grid(row=3, column=1, sticky="w", **pad)

        ttk.Label(frame, text="Min Keep Segment (sec)").grid(row=4, column=0, sticky="w", **pad)
        ttk.Entry(frame, textvariable=self.min_keep_var).grid(row=4, column=1, sticky="w", **pad)

        ttk.Label(frame, text="Pre-roll Before Speech (sec)").grid(row=5, column=0, sticky="w", **pad)
        ttk.Entry(frame, textvariable=self.pre_roll_var).grid(row=5, column=1, sticky="w", **pad)

        ttk.Label(frame, text="Post-roll After Speech (sec)").grid(row=6, column=0, sticky="w", **pad)
        ttk.Entry(frame, textvariable=self.post_roll_var).grid(row=6, column=1, sticky="w", **pad)

        ttk.Checkbutton(frame, text="Re-encode (recommended)", variable=self.reencode_var).grid(
            row=7, column=1, sticky="w", **pad
        )

        btn_row = ttk.Frame(frame)
        btn_row.grid(row=8, column=0, columnspan=3, sticky="w", padx=8, pady=8)
        self.run_btn = ttk.Button(btn_row, text="Run Trim", command=self.run_trim)
        self.run_btn.pack(side=tk.LEFT, padx=(0, 8))
        self.stop_btn = ttk.Button(btn_row, text="Stop", command=self.stop_run, state=tk.DISABLED)
        self.stop_btn.pack(side=tk.LEFT)

        ttk.Label(frame, text="Log").grid(row=9, column=0, sticky="nw", **pad)
        self.log_box = tk.Text(frame, height=16, wrap=tk.WORD)
        self.log_box.grid(row=9, column=1, columnspan=2, sticky="nsew", **pad)

        frame.columnconfigure(1, weight=1)
        frame.rowconfigure(9, weight=1)

    def browse_input(self):
        path = filedialog.askopenfilename(
            title="Select Input Video",
            filetypes=[("Video files", "*.mp4 *.mov *.mkv *.avi"), ("All files", "*.*")],
        )
        if path:
            self.input_var.set(path)
            if not self.output_var.get():
                inp = Path(path)
                self.output_var.set(str(inp.with_name(f"{inp.stem}_trimmed{inp.suffix}")))

    def browse_output(self):
        path = filedialog.asksaveasfilename(
            title="Select Output Video",
            defaultextension=".mp4",
            filetypes=[("MP4 files", "*.mp4"), ("All files", "*.*")],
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
            float(self.noise_var.get().strip())
            float(self.min_silence_var.get().strip())
            float(self.min_keep_var.get().strip())
            float(self.pre_roll_var.get().strip())
            float(self.post_roll_var.get().strip())
        except ValueError:
            messagebox.showerror(
                "Invalid values",
                "Noise, Min Silence, Min Keep, Pre-roll, and Post-roll must be numbers."
            )
            return

        cmd = [
            "python",
            str(self.script_path),
            input_path,
            output_path,
            "--noise",
            self.noise_var.get().strip(),
            "--min_silence",
            self.min_silence_var.get().strip(),
            "--min_keep",
            self.min_keep_var.get().strip(),
            "--pre_roll",
            self.pre_roll_var.get().strip(),
            "--post_roll",
            self.post_roll_var.get().strip(),
        ]
        if self.reencode_var.get():
            cmd.append("--reencode")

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
    app = TrimSilenceUI(root)
    root.mainloop()


if __name__ == "__main__":
    main()
