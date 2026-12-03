
# Reversed Garmin nüvi 255W: Hardware Bring-Up & Custom Firmware



<p align="center">
  <img src="https://img.shields.io/badge/SoC-ST%20Cartesio%20(STA2062)-blue.svg" alt="SoC">
  <img src="https://img.shields.io/badge/Core-ARM926EJ--S-orange.svg" alt="CPU Core">
  <img src="https://img.shields.io/badge/Level-Bare--Metal%20%2F%20Mainline%20DTS-brightgreen.svg" alt="Stage">
  <img src="https://img.shields.io/badge/License-MIT-yellow.svg" alt="License">
</p>

Reverse-engineering the locked proprietary architecture of the **Garmin nüvi 255W** navigation unit. This repository tracks the full low-level journey: binary disassembly in **Ghidra**, bare-metal runtime injection, proprietary `.rgn` container generation, and an ongoing **Mainline Linux Bring-Up** via custom Device Tree (`.dts`).

---

## 📌 Project Highlights & Current Status

- [x] **Zero-Brick In-Memory Injection:** Injected custom payload safely into volatile SDRAM without overwriting the factory pre-bootloader or damaging internal eMMC/NAND storage.
- [x] **Bare-Metal Graphics Engine:** Custom 16-bit RGB565 rendering pipeline (Bresenham line drawing, glyph rasterization, UI canvas).
- [x] **Touchscreen Digitizer Driver:** Custom bit-exact I2C bitstream driver for the onboard ADC digitizer with noise filtering (median-of-3 sorting, jitter thresholding).
- [x] **Mainline Device Tree Specification:** Wrote complete, Linux-compliant Device Tree matching all recovered MMIO base addresses and IRQ lines.
- [ ] **Mainline Linux Bootstrapping:** In-flight integration using Buildroot (Musl + BusyBox + Kdrive `Xfbdev` + Fixed-Point TinyGL).

---

## 🔬 Hardware Architecture & Memory Map

Extracted directly through Ghidra disassembly and validated on physical hardware:

| Component | Target Hardware | Base MMIO / Physical Address | Description / Driver |
| :--- | :--- | :--- | :--- |
| **SoC** | ST Cartesio STA2062 / STA2064 | — | 32-bit ARM926EJ-S (ARMv5TEJ, Soft-Float) |
| **SDRAM** | Internal Memory | `0x00000000` | 64 MB physical RAM (Stack: `0x01F00000`) |
| **LCD Controller** | ARM PrimeCell PL111 (CLCD) | `0x10120000` | Direct Framebuffer base at `0x01F80800` |
| **Resolution** | 4.3" TFT Panel | `480x272` | 16-bit RGB565 (9 MHz pixel clock) |
| **I2C Interface** | ST Nomadik I2C1 | `0x101F8000` | Hardware I2C Controller |
| **Touch ADC** | TI TSC2007 (or compatible) | I2C `0x48` | 12-bit Resistive Touch Digitizer |
| **Touch IRQ** | ARM PrimeCell PL061 GPIO | `0x101E4000` | Pin 21 (`PENIRQ`, falling edge) |
| **Interrupts** | ARM PrimeCell PL190 VIC | `0x10140000` | Vector Interrupt Controller |

---

## 🛠️ How It Works (The Safe Injection Pipeline)

Instead of risky eMMC flashing, the automated pipeline in `fix_stable_paint.sh` performs non-destructive code injection:
+------------------+ +--------------------+ +--------------------+
| startup.s (ASM) | ---> | paint_stable.c (C) | ---> | arm-none-eabi-gcc |
| Setup Stack SP | | Custom App & Driver| | Target: ARM926 |
+------------------+ +--------------------+ +--------------------+
|
v
+------------------+ +--------------------+ +--------------------+
| Physical Garmin | <--- | Generated .rgn | <--- | Python Injector |
| Flashed via USB | | (KpGr Container) | | Branch Patch Hook |
+------------------+ +--------------------+ +--------------------+
Code
1. **Bootstrap (`startup.s`):** Sets up the stack pointer at `0x01F00000` and branches cleanly to `main_app`.
2. **Hardware Direct Access (`paint_stable.c`):** 
   * Directly sets `LCDUPBASE` (`0x10120010`) to point to the dedicated video frame buffer.
   * Configures GPIO 21 for pin change detection.
   * Implements software 32-bit division (`div_s32`) since ARM926EJ-S lacks hardware divide instructions.
   * Queries the digitizer over I2C using multi-sample averaging to eliminate resistive screen jitter.
3. **Packaging (`fix_stable_paint.sh`):**
   * Uses an inline Python orchestrator to patch the vector table / entry jump directly in `fw_all.bin`.
   * Packages boot descriptors (Region 12) and system payload (Region 14) into a compliant `.rgn` container.

---

## 🐧 Path to Linux Bring-Up

With core MMIO blocks verified, the next phase bridges this hardware to **Mainline Linux**:

* **Device Tree (`garmin-nuvi255w.dts`):** Includes bindings for `arm,pl111` (Display), `st,nomadik-i2c`, and `ti,tsc2007` (Touch).
* **Minimal RootFS (Buildroot):** Target footprint < 8 MB packaged as an `initramfs` loaded entirely in RAM.
* **Display Server & 3D:** Lightweight **Kdrive (`Xfbdev`)** alongside a software-only **Fixed-Point TinyGL** engine optimized for integer-only ARM cores (bypassing heavy Soft-Float overhead).

---

## ⚡ Quick Start

### Build Prerequisites
```bash
sudo apt-get update
sudo apt-get install -y gcc-arm-none-eabi binutils-arm-none-eabi python3
Compile and Flash
Ensure fw_all.bin and the base .gcd file are present in the project root.
Run the automated patch toolchain:
Bash
chmod +x fix_stable_paint.sh
./fix_stable_paint.sh
Put Garmin nüvi 255W into Preboot Mode:
Hold your finger firmly on the upper-left corner of the touch panel.
Insert the Mini-USB cable connected to your workstation.
Upload the generated <HWID>01000780.rgn using your flasher or Garmin Updater.
📄 License & Disclaimer
Distributed under the MIT License. See LICENSE for details.
Disclaimer: Garmin, nüvi, and related trademarks are the property of Garmin Ltd. This repository is an independent research project conducted strictly for hardware interoperability, education, and reverse-engineering purposes.
