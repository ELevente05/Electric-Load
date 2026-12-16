# Controller bring-up notes

The signal map comes from the KiCad 9 schematic netlist and PCB pads in the supplied
`dummyload_mc.kicad_sch` and `dummyload_mc.kicad_pcb`. References below are PCB
line numbers in that upload. Board population and rework must be checked separately.

| Connection | ESP32-S3 GPIO | Handling |
|---|---|---|
| IC7 CP2102 via R21/R22 to IC2 RXD0/TXD0 | 44 / 43 | UART0, 115200 8N1. IC2 pads 36–37 at 27567–27584. R29/R30 are DNP in the native USB path. |
| FLT_ESP, RELAY_D | 8 / 9 | Request high / low. Q4 and Q17 sink the two control nodes, Q6 sinks FLT_TOR, Q8 opens the relay return. See 16377–16406, 40375–40404 and 4959–4988. |
| IC5 DAC81401 /SYNC, MOSI, SCLK, MISO, /FAULT | 10 / 11 / 12 / 13 / 40 | /SYNC held high. No SPI transfers. Active-low fault input reported as a level. |
| CONTROL_V, SHUNT_V1, OVERC_SET, FLT_TOR | 1 / 2 / 6 / 14 | ADC pin mV. Nominal 6.1× dividers R48/R49, R46/R47, R50/R51, R39/R40. CONTROL_V is the DAC command. FLT_TOR is affected by the asserted clamp. |
| Combined Current | 7 | Direct ADC input. U15 marked DNP (23794 onward) but reportedly fitted with JP7 bridged. Check offset, range and each channel separately. |
| TS1, TS2, TS3, TS4 | **15 / 17 / 16 / 18** | The handoff lists these sequentially. Both KiCad files map TS3 to IO16 and TS2 to IO17 (27333–27368). No temperature curve inferred. |
| U2 INA228 SDA / SCL / alert | 47 / 21 / 48 | A0/A1 low, address 0x40. IC2 pads 23–25 at 27459–27485. +IN on J5/J6 pin 5 only reaches U2 VBUS (18242). No direct terminal ADC identified. |

## Physical checks still needed

- Resolve the supply wiring first. IC1 (marked DNP) and IC6 have both ON/OFF
  and IN on +24 V (54398–54429 and 34542–34573). A high ON/OFF disables an
  LM2941. Verify installed parts and continuity. **Do not ground an enable tied
  to +24 V.** Check the reported removal of U7/U9, returns, backfeed paths,
  +18VA at J13.4 relative to J13.3, JP1 and RV1/TP1.
- With independent physical isolation, prove the inhibited states across reset,
  UART open, boot and supply loss. GPIO levels are requested only after setup
  begins. The CP2102 DTR/RTS network can reset the module. Verify fault polarity,
  relay contacts, DAC state, and J12/J14 pin 5 with instruments. Software cannot
  establish a fail-safe power stage.
- Check every ADC pin against a meter before interpreting readings. In particular
  validate GPIO7 input range. Do not equate shunt amplifier voltage to amps without
  confirming fitted shunts, gain, offset, reference, polarity and summing network.
  Verify sensor population and temperature curves. U2 was reported absent.
- Physical discharge requires verified terminal and group voltage, current and
  temperature feedback, driver topology, local control and protection, BMS
  permission where applicable, independently proven interruption and limits.
  J12/J14 pin 5 are analog control nodes. No direct IGBT drive is implemented.
  There is no software switch to bypass these missing prerequisites.
