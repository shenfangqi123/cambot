# CAMBOT CIM8x1 Rev A connection-level schematic

This is the electrically authoritative Rev A connection drawing. Component
values and limits are defined in `ELECTRICAL_SPEC.md`; `cim8x1_rev_a.cir` is the
simulation view. Transfer this drawing to KiCad and run ERC before PCB layout.

## Top level

```text
                                +-----------------------+
ESP32-S3 --SPI/LDAC/RESET------>| U1 AD5676R, gain = 1 |
                                | external VREF = 2.5 V |
                                +--+--+--+--+--+--+--+--+
                                   |  |  |  |  |  |  |  |
                                  V0 V1 V2 V3 V4 V5 V6 V7
                                   |  |  |  |  |  |  |  |
               +-------------------+--+--+--+--+--+--+--+----------------+
               |              16-resistor differential array             |
               |     each Vi -> RPLUS_i -> SUM_P                          |
               |     each Vi -> RMINUS_i -> SUM_N                         |
               +--------------------------+-------------------------------+
                                          | SUM_P            | SUM_N
                                      +---v---+           +---v---+
VCM 1.250 V -------------------------->| + U4A|           |U4B + |<--- VCM
                                      |OPA2320           OPA2320|
                                      |  -   |           |   -  |
                                      +--+---+           +---+--+
                                         | VOUT_P     VOUT_N |
                                         +------.   .--------+
                                                |   |
                                          AIN1  |   | AIN0
                                             +--v---v--+
ESP32-S3 <--------------- I2C -------------| U5 ADS1115|
                                             | AIN0-AIN1|
                                             +----------+
```

## Reference and power

```text
5V_IN -> low-noise 3.3 V LDO -> 3V3_A

3V3_A ---- U2 ADR4525 ---- VREF2V5
                              |
                             10k 0.1%
                              +---- U3 OPA320 follower ---- VCM (1.250 V)
                             10k 0.1%
                              |
                             GND

VREF2V5 -> U1 AD5676R reference input
VCM      -> U4A non-inverting input
VCM      -> U4B non-inverting input
```

The reference divider lower resistor is bypassed by 100 nF. U3 must be stable
at unity gain. Give each IC a local 100 nF capacitor and follow the selected
package data sheet for reference output/input capacitors.

## Differential resistor array

```text
VINA0 -- R0P 100.000k --+                 VINA0 -- R0N 40.217k --+
VINA1 -- R1P 100.000k --|                 VINA1 -- R1N 19.011k --|
VINA2 -- R2P 100.000k --|                 VINA2 -- R2N 15.801k --|
VINA3 -- R3P  10.545k --|                 VINA3 -- R3N 100.000k -|
VINA4 -- R4P 100.000k --+-- SUM_P         VINA4 -- R4N 13.687k --+-- SUM_N
VINA5 -- R5P  10.000k --|                 VINA5 -- R5N 100.000k -|
VINA6 -- R6P 100.000k --|                 VINA6 -- R6N 12.195k --|
VINA7 -- R7P 100.000k --+                 VINA7 -- R7N 10.857k --+
```

## TIA feedback and ADC

```text
                         RF_P 2.49k
                    +------/\/\/\------+ 
                    |                  |
SUM_P --------------+-- U4A(-)    U4A OUT ---- VOUT_P --100R-- AIN1
VCM ------------------- U4A(+)
                    |------ 22pF ------|

                         RF_N 2.49k
                    +------/\/\/\------+ 
                    |                  |
SUM_N --------------+-- U4B(-)    U4B OUT ---- VOUT_N --100R-- AIN0
VCM ------------------- U4B(+)
                    |------ 22pF ------|

ADS1115 setup:
  MUX = AIN0 - AIN1
  PGA = +/-2.048 V
  DR  = 860 SPS initially
  AIN2/AIN3 = optional VOUT_N/VOUT_P diagnostic routes through 0-ohm links
```

`AIN0-AIN1 = VOUT_N-VOUT_P`; a positive ADC result represents `head`.

## Mandatory design review items before PCB release

- Confirm the exact AD5676R package pinout and external-reference configuration.
- Confirm ADR4525 input/output capacitor values for its chosen package/grade.
- Simulate OPA2320 phase margin with extracted DAC output and PCB parasitics;
  select CF from 10, 22, or 47 pF based on the result.
- Confirm ESP32 GPIO assignments do not conflict with the camera, PSRAM, USB,
  boot strapping, or existing board wiring.
- Add ESD/protection appropriate to the final connector environment.
- Run KiCad ERC and an independent schematic review.

