# -*- coding: utf-8 -*-
"""
CONTROLLER BRIDGE
PS4 Bluetooth HID -> Virtual Xbox Controller

Project file: controller_bridge_settings.py

Build dependencies:
    hid
    vgamepad
    pyinstaller

ViGEmBus must be installed separately.
"""

import tkinter as tk
from tkinter import ttk, messagebox, colorchooser
import threading
import queue
import json
import os
import time
import subprocess

try:
    import hid
except ImportError:
    hid = None

try:
    import vgamepad as vg
except ImportError:
    vg = None


APP_NAME = "Controller Bridge"
CONFIG_FILE = "controller_bridge_config.json"

VID = 0x054C
PID = 0x09CC

BG = "#0b1020"
PANEL = "#121b30"
PANEL2 = "#1b2942"
ACCENT = "#7567ff"
TEXT = "#f1f5f9"
MUTED = "#94a3b8"
GREEN = "#22c55e"
RED = "#ef4444"

PHYSICAL_BUTTONS = [
    "CROSS", "CIRCLE", "SQUARE", "TRIANGLE",
    "L1", "R1", "L2", "R2",
    "SHARE", "OPTIONS", "L3", "R3",
    "UP", "DOWN", "LEFT", "RIGHT"
]

OUTPUT_BUTTONS = [
    "A", "B", "X", "Y",
    "LB", "RB", "BACK", "START",
    "L3", "R3", "UP", "DOWN", "LEFT", "RIGHT",
    "NONE"
]

DEFAULT_MAPPING = {
    "CROSS": "A",
    "CIRCLE": "B",
    "SQUARE": "X",
    "TRIANGLE": "Y",
    "L1": "LB",
    "R1": "RB",
    "L2": "LT",
    "R2": "RT",
    "SHARE": "BACK",
    "OPTIONS": "START",
    "L3": "L3",
    "R3": "R3",
    "UP": "UP",
    "DOWN": "DOWN",
    "LEFT": "LEFT",
    "RIGHT": "RIGHT"
}


def load_settings():
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_settings(data):
    try:
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4, ensure_ascii=False)
        return True
    except Exception:
        return False


def driver_installed():
    try:
        result = subprocess.run(
            ["sc", "query", "ViGEmBus"],
            capture_output=True,
            text=True,
            timeout=5
        )
        return (
            "RUNNING" in result.stdout
            or "STOPPED" in result.stdout
        )
    except Exception:
        return False


def clamp(value, low, high):
    return max(low, min(high, value))


def axis_value(value):
    return int((clamp(value, 0, 255) - 127.5) * 257)


class ControllerBridge:

    def __init__(self, root):
        self.root = root
        self.root.title(APP_NAME)
        self.root.geometry("1100x740")
        self.root.minsize(900, 620)
        self.root.configure(bg=BG)

        self.settings = load_settings()

        self.mapping = self.settings.get(
            "mapping", DEFAULT_MAPPING.copy()
        )

        self.sensitivity = tk.DoubleVar(
            value=self.settings.get("sensitivity", 1.0)
        )

        self.deadzone = tk.IntVar(
            value=self.settings.get("deadzone", 5000)
        )

        self.led_color = self.settings.get(
            "led_color", "#7567ff"
        )

        self.devices = []
        self.device = None
        self.gamepad = None
        self.running = False
        self.reader_thread = None

        self.data_queue = queue.Queue()
        self.last_report = None
        self.last_pressed = set()

        self.status = tk.StringVar(value="Disconnected")
        self.device_name = tk.StringVar(value="No controller")
        self.last_button = tk.StringVar(value="Waiting for input")
        self.led_status = tk.StringVar(
            value="Hardware LED support not verified"
        )

        self.build_style()
        self.build_interface()

        self.refresh_devices()

        self.root.after(40, self.process_queue)
        self.root.protocol("WM_DELETE_WINDOW", self.close)

    # ---------------- UI ----------------

    def build_style(self):
        style = ttk.Style()
        style.theme_use("clam")

        style.configure(
            "TCombobox",
            fieldbackground=PANEL2,
            background=PANEL2,
            foreground=TEXT,
            arrowcolor=TEXT
        )

        style.map(
            "TCombobox",
            fieldbackground=[("readonly", PANEL2)],
            foreground=[("readonly", TEXT)]
        )

    def make_label(self, parent, text, size=11,
                   color=TEXT, bold=False):
        return tk.Label(
            parent,
            text=text,
            bg=parent.cget("bg"),
            fg=color,
            font=(
                "Segoe UI",
                size,
                "bold" if bold else "normal"
            )
        )

    def make_button(self, parent, text, command,
                    color=ACCENT):
        return tk.Button(
            parent,
            text=text,
            command=command,
            bg=color,
            fg="white",
            activebackground=color,
            activeforeground="white",
            relief="flat",
            bd=0,
            padx=15,
            pady=10,
            cursor="hand2",
            font=("Segoe UI", 10, "bold")
        )

    def make_card(self, parent, title):
        card = tk.Frame(
            parent,
            bg=PANEL,
            padx=18,
            pady=16
        )
        card.pack(fill="x", padx=16, pady=8)

        self.make_label(
            card, title, 13, TEXT, True
        ).pack(anchor="w", pady=(0, 12))

        return card

    def build_interface(self):
        header = tk.Frame(self.root, bg=BG)
        header.pack(fill="x", padx=24, pady=18)

        tk.Label(
            header,
            text="CONTROLLER BRIDGE",
            bg=BG,
            fg=TEXT,
            font=("Segoe UI", 23, "bold")
        ).pack(side="left")

        tk.Label(
            header,
            text="PS4 BLUETOOTH  →  XBOX",
            bg=BG,
            fg=ACCENT,
            font=("Segoe UI", 11, "bold")
        ).pack(side="right")

        body = tk.Frame(self.root, bg=BG)
        body.pack(fill="both", expand=True)

        self.sidebar = tk.Frame(
            body, bg=PANEL, width=195
        )
        self.sidebar.pack(side="left", fill="y", padx=(15, 0))
        self.sidebar.pack_propagate(False)

        self.content = tk.Frame(body, bg=BG)
        self.content.pack(side="right", fill="both", expand=True)

        self.pages = {}

        for title, page in [
            ("Dashboard", "dashboard"),
            ("Button Mapping", "mapping"),
            ("Lighting", "lighting"),
            ("Settings", "settings"),
            ("Requirements", "requirements")
        ]:
            self.make_button(
                self.sidebar,
                title,
                lambda p=page: self.show_page(p),
                PANEL2
            ).pack(fill="x", padx=10, pady=5)

        self.create_dashboard()
        self.create_mapping_page()
        self.create_lighting_page()
        self.create_settings_page()
        self.create_requirements_page()

        self.show_page("dashboard")

    def create_page(self, name):
        page = tk.Frame(self.content, bg=BG)
        self.pages[name] = page
        return page

    def show_page(self, name):
        for page in self.pages.values():
            page.pack_forget()

        self.pages[name].pack(fill="both", expand=True)

    # ---------------- DASHBOARD ----------------

    def create_dashboard(self):
        page = self.create_page("dashboard")

        self.make_label(
            page, "Dashboard", 22, TEXT, True
        ).pack(anchor="w", padx=20, pady=18)

        card = self.make_card(page, "Controller Device")

        self.device_combo = ttk.Combobox(
            card,
            state="readonly",
            width=45
        )
        self.device_combo.pack(side="left", padx=5)

        self.make_button(
            card, "Refresh", self.refresh_devices
        ).pack(side="left", padx=5)

        self.make_button(
            card, "Connect", self.connect_device, GREEN
        ).pack(side="left", padx=5)

        self.make_button(
            card, "Disconnect", self.disconnect_device, RED
        ).pack(side="left", padx=5)

        status_card = self.make_card(
            page, "Connection Status"
        )

        self.make_label(
            status_card, "Status:", 11, MUTED
        ).pack(anchor="w")

        self.make_label(
            status_card, "", 15, GREEN, True
        ).pack(anchor="w")

        tk.Label(
            status_card,
            textvariable=self.status,
            bg=PANEL,
            fg=GREEN,
            font=("Segoe UI", 15, "bold")
        ).pack(anchor="w")

        tk.Label(
            status_card,
            textvariable=self.device_name,
            bg=PANEL,
            fg=MUTED,
            font=("Segoe UI", 10)
        ).pack(anchor="w", pady=5)

        input_card = self.make_card(
            page, "Live Button Monitor"
        )

        tk.Label(
            input_card,
            textvariable=self.last_button,
            bg=PANEL,
            fg=ACCENT,
            font=("Segoe UI", 18, "bold")
        ).pack(anchor="w")

        self.make_label(
            input_card,
            "Raw controller data:",
            10,
            MUTED
        ).pack(anchor="w", pady=(12, 3))

        tk.Label(
            input_card,
            textvariable=self.raw_data if hasattr(
                self, "raw_data"
            ) else self.last_button,
            bg=PANEL,
            fg=MUTED,
            font=("Consolas", 9)
        ).pack(anchor="w")

    # ---------------- BUTTON MAPPING ----------------

    def create_mapping_page(self):
        page = self.create_page("mapping")

        self.make_label(
            page, "Button Mapping", 22, TEXT, True
        ).pack(anchor="w", padx=20, pady=18)

        card = self.make_card(
            page, "Change controller buttons"
        )

        self.mapping_vars = {}

        for physical in PHYSICAL_BUTTONS:
            row = tk.Frame(card, bg=PANEL)
            row.pack(fill="x", pady=4)

            tk.Label(
                row,
                text=physical,
                width=15,
                anchor="w",
                bg=PANEL,
                fg=TEXT,
                font=("Segoe UI", 10, "bold")
            ).pack(side="left")

            variable = tk.StringVar(
                value=self.mapping.get(
                    physical,
                    DEFAULT_MAPPING[physical]
                )
            )

            self.mapping_vars[physical] = variable

            combo = ttk.Combobox(
                row,
                textvariable=variable,
                values=OUTPUT_BUTTONS,
                state="readonly",
                width=15
            )
            combo.pack(side="left")

        self.make_button(
            card, "Save Mapping", self.save_all_settings, GREEN
        ).pack(anchor="e", pady=12)

        self.make_button(
            card, "Restore Defaults", self.reset_mapping, RED
        ).pack(anchor="e")

    def reset_mapping(self):
        self.mapping = DEFAULT_MAPPING.copy()

        for name, variable in self.mapping_vars.items():
            variable.set(self.mapping[name])

        self.save_all_settings()

    # ---------------- LIGHTING ----------------

    def create_lighting_page(self):
        page = self.create_page("lighting")

        self.make_label(
            page, "Lighting", 22, TEXT, True
        ).pack(anchor="w", padx=20, pady=18)

        card = self.make_card(
            page, "Controller LED"
        )

        self.led_preview = tk.Label(
            card,
            text="      ",
            bg=self.led_color,
            width=15,
            height=2
        )
        self.led_preview.pack(anchor="w", pady=8)

        self.make_button(
            card,
            "Choose Color",
            self.choose_led_color
        ).pack(anchor="w", pady=5)

        tk.Label(
            card,
            textvariable=self.led_status,
            bg=PANEL,
            fg=MUTED,
            wraplength=600,
            justify="left"
        ).pack(anchor="w", pady=12)

        self.make_label(
            card,
            "Color selection is saved in the app. Actual controller LED control requires a compatible Bluetooth LED protocol.",
            10,
            MUTED
        ).pack(anchor="w")

    def choose_led_color(self):
        color = colorchooser.askcolor(
            color=self.led_color,
            title="Choose controller color"
        )

        if color and color[1]:
            self.led_color = color[1]
            self.led_preview.configure(bg=self.led_color)
            self.save_all_settings()

    # ---------------- SETTINGS ----------------

    def create_settings_page(self):
        page = self.create_page("settings")

        self.make_label(
            page, "Settings", 22, TEXT, True
        ).pack(anchor="w", padx=20, pady=18)

        card = self.make_card(
            page, "Analog Sensitivity"
        )

        tk.Scale(
            card,
            from_=0.2,
            to=2.0,
            resolution=0.05,
            orient="horizontal",
            variable=self.sensitivity,
            bg=PANEL,
            fg=TEXT,
            troughcolor=PANEL2,
            highlightthickness=0,
            length=450
        ).pack(anchor="w")

        deadzone_card = self.make_card(
            page, "Analog Deadzone"
        )

        tk.Scale(
            deadzone_card,
            from_=0,
            to=20000,
            resolution=500,
            orient="horizontal",
            variable=self.deadzone,
            bg=PANEL,
            fg=TEXT,
            troughcolor=PANEL2,
            highlightthickness=0,
            length=450
        ).pack(anchor="w")

        self.make_button(
            page,
            "Save Settings",
            self.save_all_settings,
            GREEN
        ).pack(anchor="e", padx=20, pady=15)

    # ---------------- REQUIREMENTS ----------------

    def create_requirements_page(self):
        page = self.create_page("requirements")

        self.make_label(
            page, "Requirements", 22, TEXT, True
        ).pack(anchor="w", padx=20, pady=18)

        card = self.make_card(
            page, "Required Components"
        )

        self.make_label(
            card,
            "Python HID library: " +
            ("Available" if hid else "Missing"),
            11,
            GREEN if hid else RED
        ).pack(anchor="w", pady=5)

        self.make_label(
            card,
            "Virtual Xbox library: " +
            ("Available" if vg else "Missing"),
            11,
            GREEN if vg else RED
        ).pack(anchor="w", pady=5)

        self.make_label(
            card,
            "ViGEmBus driver: " +
            ("Detected" if driver_installed() else "Not detected"),
            11,
            GREEN if driver_installed() else RED
        ).pack(anchor="w", pady=5)

        self.make_button(
            card,
            "Open ViGEmBus Information",
            self.open_driver_info
        ).pack(anchor="w", pady=10)

    def open_driver_info(self):
        if messagebox.askyesno(
            "External driver",
            "Open the ViGEmBus project information page?"
        ):
            import webbrowser
            webbrowser.open(
                "https://github.com/nefarius/ViGEmBus"
            )

    # ---------------- DEVICE DISCOVERY ----------------

    def refresh_devices(self):
        if hid is None:
            messagebox.showerror(
                "Missing library",
                "HID library is unavailable in this build."
            )
            return

        try:
            self.devices = []

            found = hid.enumerate(VID, PID)

            for item in found:
                path = item.get("path")

                if not path:
                    continue

                name = item.get(
                    "product_string",
                    "Wireless Controller"
                )

                self.devices.append({
                    "path": path,
                    "name": name,
                    "interface": item.get("interface_number")
                })

            self.device_combo["values"] = [
                f"{item['name']} - {i}"
                for i, item in enumerate(self.devices)
            ]

            if self.devices:
                self.device_combo.current(0)
            else:
                messagebox.showinfo(
                    "Controller",
                    "No matching controller was found.\n"
                    "Make sure Bluetooth is connected."
                )

        except Exception as error:
            messagebox.showerror(
                "Device error",
                str(error)
            )

    # ---------------- CONNECT ----------------

    def connect_device(self):
        if hid is None or vg is None:
            messagebox.showerror(
                "Missing components",
                "Required libraries are missing."
            )
            return

        if not self.devices:
            self.refresh_devices()
            return

        index = self.device_combo.current()

        if index < 0:
            return

        if not driver_installed():
            messagebox.showwarning(
                "Driver required",
                "ViGEmBus driver was not detected.\n"
                "Install the required driver separately."
            )
            return

        try:
            selected = self.devices[index]

            self.device = hid.device()
            self.device.open_path(selected["path"])

            self.device.set_nonblocking(True)

            self.gamepad = vg.VX360Gamepad()

            self.running = True

            self.status.set("Connected")
            self.device_name.set(selected["name"])

            self.reader_thread = threading.Thread(
                target=self.read_loop,
                daemon=True
            )
            self.reader_thread.start()

        except Exception as error:
            self.disconnect_device()

            messagebox.showerror(
                "Connection failed",
                str(error)
            )

    # ---------------- DISCONNECT ----------------

    def disconnect_device(self):
        self.running = False

        if self.device:
            try:
                self.device.close()
            except Exception:
                pass

        self.device = None

        if self.gamepad:
            try:
                self.gamepad.reset()
                self.gamepad.update()
            except Exception:
                pass

        self.gamepad = None

        self.status.set("Disconnected")
        self.device_name.set("No controller")

    # ---------------- BLUETOOTH INPUT ----------------

    def read_loop(self):
        """
        Common DS4 Bluetooth report:
        Report ID 0x11.
        Report payload offsets vary between controller clones.

        This parser handles the commonly used DS4 Bluetooth layout.
        Verify it against the actual device reports before relying on it.
        """

        while self.running:
            try:
                report = self.device.read(128)

                if report:
                    self.data_queue.put(list(report))

                else:
                    time.sleep(0.005)

            except Exception as error:
                self.data_queue.put({
                    "error": str(error)
                })
                break

    # ---------------- REPORT PARSING ----------------

    def parse_report(self, data):
        if len(data) < 10:
            return None

        report_id = data[0]

        if report_id not in (0x01, 0x11):
            return None

        if report_id == 0x11:
            offset = 3
        else:
            offset = 0

        if len(data) < offset + 10:
            return None

        lx = data[offset + 1]
        ly = data[offset + 2]
        rx = data[offset + 3]
        ry = data[offset + 4]

        buttons0 = data[offset + 5]
        buttons1 = data[offset + 6]
        buttons2 = data[offset + 7]

        dpad = buttons0 & 0x0F

        pressed = set()

        if buttons0 & 0x10:
            pressed.add("SQUARE")

        if buttons0 & 0x20:
            pressed.add("CROSS")

        if buttons0 & 0x40:
            pressed.add("CIRCLE")

        if buttons0 & 0x80:
            pressed.add("TRIANGLE")

        if buttons1 & 0x01:
            pressed.add("L1")

        if buttons1 & 0x02:
            pressed.add("R1")

        if buttons1 & 0x10:
            pressed.add("SHARE")

        if buttons1 & 0x20:
            pressed.add("OPTIONS")

        if buttons1 & 0x40:
            pressed.add("L3")

        if buttons1 & 0x80:
            pressed.add("R3")

        dpad_map = {
            0: {"UP"},
            1: {"UP", "RIGHT"},
            2: {"RIGHT"},
            3: {"DOWN", "RIGHT"},
            4: {"DOWN"},
            5: {"DOWN", "LEFT"},
            6: {"LEFT"},
            7: {"UP", "LEFT"},
        }

        pressed.update(dpad_map.get(dpad, set()))

        return {
            "lx": lx,
            "ly": ly,
            "rx": rx,
            "ry": ry,
            "buttons": pressed,
            "l2": data[offset + 8],
            "r2": data[offset + 9],
            "raw": data
        }

    # ---------------- VIRTUAL XBOX ----------------

    def apply_mapping(self, pressed):
        if not self.gamepad:
            return

        mapped = set()

        for physical in pressed:
            output = self.mapping.get(physical, "NONE")

            if output != "NONE":
                mapped.add(output)

        self.gamepad.reset()

        button_enum = {
            "A": vg.XUSB_BUTTON.XUSB_GAMEPAD_A,
            "B": vg.XUSB_BUTTON.XUSB_GAMEPAD_B,
            "X": vg.XUSB_BUTTON.XUSB_GAMEPAD_X,
            "Y": vg.XUSB_BUTTON.XUSB_GAMEPAD_Y,
            "LB": vg.XUSB_BUTTON.XUSB_GAMEPAD_LEFT_SHOULDER,
            "RB": vg.XUSB_BUTTON.XUSB_GAMEPAD_RIGHT_SHOULDER,
            "BACK": vg.XUSB_BUTTON.XUSB_GAMEPAD_BACK,
            "START": vg.XUSB_BUTTON.XUSB_GAMEPAD_START,
            "L3": vg.XUSB_BUTTON.XUSB_GAMEPAD_LEFT_THUMB,
            "R3": vg.XUSB_BUTTON.XUSB_GAMEPAD_RIGHT_THUMB,
            "UP": vg.XUSB_BUTTON.XUSB_GAMEPAD_DPAD_UP,
            "DOWN": vg.XUSB_BUTTON.XUSB_GAMEPAD_DPAD_DOWN,
            "LEFT": vg.XUSB_BUTTON.XUSB_GAMEPAD_DPAD_LEFT,
            "RIGHT": vg.XUSB_BUTTON.XUSB_GAMEPAD_DPAD_RIGHT
        }

        for output in mapped:
            if output in button_enum:
                self.gamepad.press_button(
                    button=button_enum[output]
                )

        self.gamepad.update()

    def apply_axes(self, parsed):
        if not self.gamepad:
            return

        sensitivity = self.sensitivity.get()
        deadzone = self.deadzone.get()

        def process(value, invert=False):
            result = axis_value(value)

            if invert:
                result = -result

            result = int(result * sensitivity)

            if abs(result) < deadzone:
                result = 0

            return clamp(result, -32768, 32767)

        self.gamepad.left_joystick(
            x_value=process(parsed["lx"]),
            y_value=process(parsed["ly"], True)
        )

        self.gamepad.right_joystick(
            x_value=process(parsed["rx"]),
            y_value=process(parsed["ry"], True)
        )

        self.gamepad.left_trigger(
            value=clamp(parsed["l2"] * 257, 0, 65535)
        )

        self.gamepad.right_trigger(
            value=clamp(parsed["r2"] * 257, 0, 65535)
        )

        self.gamepad.update()

    # ---------------- QUEUE ----------------

    def process_queue(self):
        try:
            while True:
                item = self.data_queue.get_nowait()

                if isinstance(item, dict) and "error" in item:
                    self.status.set("Input error")
                    self.last_button.set(item["error"])
                    self.disconnect_device()
                    break

                parsed = self.parse_report(item)

                if not parsed:
                    continue

                self.last_report = parsed

                self.last_pressed = parsed["buttons"]

                if self.last_pressed:
                    self.last_button.set(
                        "Pressed: " +
                        ", ".join(sorted(self.last_pressed))
                    )
                else:
                    self.last_button.set("No button pressed")

                self.apply_mapping(parsed["buttons"])
                self.apply_axes(parsed)

        except queue.Empty:
            pass

        self.root.after(40, self.process_queue)

    # ---------------- SAVE ----------------

    def save_all_settings(self):
        if hasattr(self, "mapping_vars"):
            for key, variable in self.mapping_vars.items():
                self.mapping[key] = variable.get()

        data = {
            "mapping": self.mapping,
            "sensitivity": self.sensitivity.get(),
            "deadzone": self.deadzone.get(),
            "led_color": self.led_color
        }

        if save_settings(data):
            messagebox.showinfo(
                "Saved",
                "Settings saved successfully."
            )
        else:
            messagebox.showerror(
                "Error",
                "Could not save settings."
            )

    # ---------------- CLOSE ----------------

    def close(self):
        self.disconnect_device()
        self.root.destroy()


def main():
    root = tk.Tk()
    app = ControllerBridge(root)
    root.mainloop()


if __name__ == "__main__":
    main()
