# Reversed Garmin nüvi 255W (Hardware Bring-up & Custom Firmware)

[![Architecture](https://img.shields.io/badge/Arch-ARM926EJ--S-blue.svg)](https://en.wikipedia.org/wiki/ARM9)
[![License](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Status](https://img.shields.io/badge/Status-BareMetal%20Functional%20%2F%20Linux%20Bringup-orange.svg)]()

Complete reverse engineering, bare-metal runtime injection, and Linux Device Tree bring-up for the **Garmin nüvi 255W** GPS navigator (STMicroelectronics Cartesio STA2062/STA2064 SoC).

---

## 📸 Demo Preview

*(Insert photo or video of custom bare-metal canvas running on device here)*
> Custom bare-metal paint application running directly in RAM with active touchscreen digitizer and direct framebuffer rasterization.

---

## 🔍 Overview & Reverse Engineering Feat

The Garmin nüvi 255W is a proprietary, locked-down navigation device. By analyzing factory ROM binaries via **Ghidra**, the following undocumented/proprietary memory-mapped I/O (MMIO) peripherals and configurations were mapped from scratch:

* **SoC:** STMicroelectronics Cartesio (STA2062 / STA2064 family)
* **Core:** ARM926EJ-S (ARMv5TEJ architecture, no hardware FPU)
* **Display Controller:** ARM PrimeCell PL110/PL111 (CLCD) mapped at `0x10120000`
  * Framebuffer Register (`LCDUPBASE`): `0x10120010`
  * Target Physical FB Base: `0x01F80800`
  * Resolution: `480x272` @ 16-bit RGB565
* **Touchscreen Controller:** TI TSC2007 (or compatible 12-bit ADC)
  * Bus: I2C1 mapped at `0x101F8000`
  * Slave Address: `0x48`
  * Interrupt (`PENIRQ`): GPIO Pin 21 on PrimeCell PL061 bank at `0x101E4000`
* **RAM Layout:** 64 MB SDRAM starting at `0x00000000`
  * Bare-metal Stack Pointer: `0x01F00000`

---

## ⚙️ Architecture & Injection Pipeline

Instead of risking a brick by overwriting the primary pre-bootloader in eMMC/NAND, this project utilizes a safe **in-memory payload injection technique**:

1. **Assembly Trampoline (`startup.s`):**
   * Sets up a safe stack pointer at `0x01F00000`.
   * Branches execution to the injected bare-metal entry point.
2. **Bare-metal Paint Application (`paint_stable.c`):**
   * Implements a full software drawing pipeline (Bresenham line algorithm, median-of-3 jitter filters, software integer division `div_s32`).
   * Talks directly to the I2C registers to sample X/Y coordinates and pressure metrics (`rz`) from the TSC2007.
3. **Automated Packer (`fix_stable_paint.sh`):**
   * Compiles code using `arm-none-eabi-gcc` targeted for `-mcpu=arm926ej-s`.
   * Patches `fw_all.bin` with branch redirection (`0xEA...`).
   * Wraps boot sections (Region 12) and main system payload (Region 14) into Garmin's native `KpGr` container (`.rgn`).
   * Flashes safely via Garmin Preboot mode over USB.

---

## 📂 Repository Contents

```text
.
├── fix_stable_paint.sh       # Automated build & packaging script
├── garmin-nuvi255w.dts       # Linux Device Tree Source for STA2062 bringup
├── paint_stable.c            # Bare-metal canvas, I2C driver & touch engine
├── startup.s                 # Assembly runtime bootstrap
└── README.md                 # Project documentation
