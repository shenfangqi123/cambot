# CAMBOT 8x1 CIM bench-build purchase list

This document is the authoritative hardware profile for the hand-wired proof of
concept. It keeps the electrical mapping in `ELECTRICAL_SPEC.md` but replaces
PCB-oriented bare IC choices with evaluation boards, breakout boards, adapters,
and adjustable weight elements.

## 1. Purchase list

### Essential active hardware

| Qty | Search/order name | Required specification | Recommended purchasable item |
|---:|---|---|---|
| 1 | 8-channel precision DAC evaluation board | 8 outputs, 16-bit, SPI, internal 2.5 V reference, output range selectable to 0-2.5 V | **TI DAC80508-04EVM** |
| 1 | Differential ADC breakout | ADS1115, 16-bit, I2C, differential A0-A1, PGA, 3.3 V operation | **Adafruit ADS1115 breakout, Product 1085**, or an authentic ADS1115 module |
| 1 | Dual precision op amp | RRIO, 3.3 V operation, low offset, dual channel | **TI OPA2320AID**, SOIC-8 |
| 1 | SOIC-8 to DIP-8 adapter | 1.27 mm SOIC/SOP to 2.54 mm breadboard | Generic adapter plus two 1x4 2.54 mm headers; preassembled preferred |
| 1 | 1.25 V reference | 1.25 V, <=0.2% initial accuracy, 3.3 V input | **TI REF3112AIDBZR**, SOT-23-3 |
| 1 | SOT-23-3 breakout adapter | SOT-23-3 to 2.54 mm | Generic adapter; preassembled preferred |

The DAC80508-04EVM is the preferred expensive item because it removes the need
to solder a 3 mm QFN DAC. It exposes all eight outputs on header J11: OUT7, OUT6,
OUT5, OUT4, OUT3, OUT2, OUT1, OUT0 on even pins 2 through 16, with ground on the
odd pins. It also exposes external SPI lines and can be powered/configured over
USB. Configure the DAC80508 output span to 0-2.5 V using its internal reference.

Acceptable DAC substitute: **TI DAC8568EVM**, also an eight-channel 16-bit SPI
DAC EVM with a 2.5 V internal reference. Do not substitute a single-channel DAC,
PWM filter, or two unrelated low-cost DAC boards for the first accuracy test.

### Sixteen weight elements

Use exactly 16 adjustable/fixed conductance elements:

| Qty | Item | Specification | Use |
|---:|---|---|---|
| 8 | Precision fixed resistor | 100 kOhm, 0.1%, <=25 ppm/degC, metal/thin film | Inactive side of each differential weight |
| 8 | Multiturn trimmer | 50 kOhm, 25-turn cermet, through-hole | Active side of each differential weight |

Recommended trimmer: **Bourns 3296W-1-503LF** or a genuine equivalent: 50 kOhm,
multiturn, cermet, through-hole. Configure it as a rheostat by tying the wiper to
one end terminal. Measure resistance between the tied pair and the remaining end.

Set the eight trimmers before insertion:

| Feature | Column | Target resistance |
|---:|---|---:|
| 0 | MINUS | 40.217 kOhm |
| 1 | MINUS | 19.011 kOhm |
| 2 | MINUS | 15.801 kOhm |
| 3 | PLUS | 10.545 kOhm |
| 4 | MINUS | 13.687 kOhm |
| 5 | PLUS | 10.000 kOhm |
| 6 | MINUS | 12.195 kOhm |
| 7 | MINUS | 10.857 kOhm |

The other side of every row is its 100 kOhm fixed resistor. A trimmer is more
appropriate than approximating uncommon values with 1% E-series resistors. Record
all sixteen measured values to at least 10 Ohm resolution before power is applied.

### TIA, filtering, and wiring passives

| Qty | Item | Specification |
|---:|---|---|
| 2 | TIA feedback resistor | 2.49 kOhm, 0.1%, <=25 ppm/degC |
| 2 each | TIA capacitors for selection | 10 pF, 22 pF, 47 pF, C0G/NP0 |
| 2 | ADC series resistor | 100 Ohm, 1% |
| 1 | REF3112 input bypass | 0.47 uF, X7R, >=6.3 V |
| 3 | Local supply bypass | 100 nF, X7R, >=6.3 V |
| 2 | Local bulk bypass | 1 uF, X7R, >=6.3 V |
| 1 | Supply bulk bypass | 10 uF, X7R/electrolytic, >=6.3 V |
| 1 | I2C pull-up pair | 4.7 kOhm x2, only if the ADC module does not include pull-ups |

Start with 22 pF across each 2.49 kOhm feedback resistor. If the oscilloscope
shows ringing, try 47 pF; if settling is clean but unnecessarily slow, test 10 pF.

### Mechanical and test equipment

| Qty | Item | Minimum specification |
|---:|---|---|
| 2 | Full-size solderless breadboard | Good-quality, 830 tie points |
| 1 set | Solid-core jumpers | 22 AWG, short pre-cut wires preferred |
| 20+ | Male/female Dupont jumpers | For EVM and ESP32 headers |
| 1 | Digital multimeter | Resistance resolution <=10 Ohm around 10-50 kOhm; DC mV mode |
| 1 | Oscilloscope | 2 channels, >=20 MHz; required to rule out TIA oscillation |
| 1 | 5 V USB supply/cable | Powers the DAC EVM; use the EVM's documented USB supply path |
| 1 | 3.3 V source | ESP32 3.3 V is acceptable for REF3112, OPA2320, and ADS1115 during first test |

An oscilloscope is not optional for declaring success: an oscillating TIA can
produce plausible average ADC readings while the analog circuit is invalid.

## 2. Breadboard placement

Use one breadboard only for the OPA2320, REF3112, TIA feedback parts, and ADC.
Use the second for the sixteen weight elements. Keep the two summing-node wires
under 5 cm, and place the OPA2320 at the edge nearest the resistor board.

```text
DAC EVM J11                       resistor board                  analog board

OUT0 ----+---- 100k or trim ---- SUM_P ---------------------- OPA2320 pin 2
         +---- trim or 100k ---- SUM_N ---------------------- OPA2320 pin 6
OUT1 ----+---- 100k or trim ---- SUM_P
         +---- trim or 100k ---- SUM_N
 ...
OUT7 ----+---- 100k or trim ---- SUM_P
         +---- trim or 100k ---- SUM_N
```

Do not use long daisy-chained jumper loops for SUM_P/SUM_N. Run one short bus for
each sum column and connect the OPA2320 directly at its end.

## 3. Exact OPA2320 breadboard wiring

For the standard OPA2320 SOIC-8 pinout, after it is mounted on the DIP adapter:

| Pin | Connection |
|---:|---|
| 1 | `VOUT_P` |
| 2 | `SUM_P`, inverting input A |
| 3 | `VCM_1V25`, non-inverting input A |
| 4 | GND |
| 5 | `VCM_1V25`, non-inverting input B |
| 6 | `SUM_N`, inverting input B |
| 7 | `VOUT_N` |
| 8 | 3.3 V |

Connect 2.49 kOhm in parallel with the selected C0G capacitor from pin 1 to pin
2, and another identical pair from pin 7 to pin 6. Place a 100 nF capacitor from
pin 8 to pin 4 immediately beside the adapter. Confirm pin 1/orientation against
the actual package data sheet before power is applied.

## 4. REF3112 and ADC wiring

Mount REF3112 on its SOT-23 adapter and connect according to the adapter labels
and TI data sheet, not an assumed adapter pin order:

```text
REF3112 IN  -> 3.3 V
REF3112 GND -> GND
REF3112 OUT -> VCM_1V25 -> OPA2320 pins 3 and 5
0.47 uF from IN to GND, close to the device
```

ADS1115 breakout:

```text
VDD -> 3.3 V
GND -> common GND
SDA/SCL -> unused compatible ESP32 GPIOs
A0 <- 100 Ohm <- VOUT_N
A1 <- 100 Ohm <- VOUT_P
```

Configure differential conversion `A0-A1`, PGA `+/-2.048 V`, initially 860 SPS.
Positive conversion means `head`.

## 5. Weight wiring table

`F` means a 100 kOhm fixed resistor; `T(value)` means a trimmer adjusted to the
shown value.

| DAC output | To SUM_P | To SUM_N |
|---|---|---|
| OUT0 | F(100 k) | T(40.217 k) |
| OUT1 | F(100 k) | T(19.011 k) |
| OUT2 | F(100 k) | T(15.801 k) |
| OUT3 | T(10.545 k) | F(100 k) |
| OUT4 | F(100 k) | T(13.687 k) |
| OUT5 | T(10.000 k) | F(100 k) |
| OUT6 | F(100 k) | T(12.195 k) |
| OUT7 | F(100 k) | T(10.857 k) |

## 6. Power and ground

- Power DAC80508-04EVM from USB and select its documented 3.3 V VDD/VIO setup.
- Power OPA2320, REF3112, and ADS1115 from the ESP32 3.3 V rail.
- Connect DAC EVM GND, ESP32 GND, ADC GND, REF3112 GND, and OPA2320 pin 4.
- Make this common-ground connection before connecting any DAC output.
- Never apply a DAC output while the OPA2320/VCM circuit is unpowered.

The hand-wired version intentionally uses REF3112 directly as VCM. It only drives
two CMOS op-amp inputs, so it does not carry column current. The op-amp outputs
supply/sink the feedback currents.

## 7. First-power sequence

1. With DAC and resistor array disconnected, power REF3112 and verify `VCM` is
   1.2475 to 1.2525 V.
2. Power OPA2320 with no weight connections. Both outputs must equal VCM within
   about 5 mV and show no oscillation on the scope.
3. Configure all DAC outputs to the measured VCM. Verify all eight with the DMM.
4. Connect only OUT5 through its 10.000 k PLUS trimmer and 100 k MINUS resistor.
5. Raise OUT5 by 0.25 V. `VOUT_P` must fall more than `VOUT_N`, making
   `VOUT_N-VOUT_P` positive.
6. Return OUT5 to VCM, then test OUT7. Raising OUT7 must make the differential
   result negative.
7. Only after both signs are correct, connect the remaining six rows.

## 8. What not to buy/use for Rev A

- Eight PWM-to-RC channels: ripple and time skew obscure the CIM measurement.
- Eight single-turn potentiometers: insufficient adjustment resolution and poor
  repeatability.
- LM358 as the TIA: input/output headroom and offset are inferior for this 3.3 V
  precision measurement.
- 5% carbon-film weight resistors.
- An ADS1015 sold as ADS1115: ADS1015 is only 12-bit.
- Unbranded DAC/ADC modules with sanded or unverifiable part markings for the
  final accuracy report.

## 9. Procurement references

- TI DAC80508-04EVM and its header definitions:
  https://www.ti.com/tool/DAC80508-04EVM
- DAC80508 specifications: 8 channels, 16 bit, SPI, internal 2.5 V reference:
  https://www.ti.com/product/DAC80508
- Adafruit ADS1115 breakout, Product 1085:
  https://www.adafruit.com/product/1085
- TI OPA2320:
  https://www.ti.com/product/OPA2320
- TI REF3112 orderable part REF3112AIDBZR:
  https://www.ti.com/product/REF3112/part-details/REF3112AIDBZR

Buy active ICs/EVMs from TI, DigiKey, Mouser, Farnell/element14, RS, or another
authorized distributor when possible. Marketplace modules are acceptable for
early wiring practice, but their results should not be used as the final accuracy
evidence unless the device identity and schematic are verified.

