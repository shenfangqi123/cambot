# CAMBOT 8x1 differential CIM electrical specification (Rev A)

Status: pre-layout engineering specification for the fixed-resistor proof of concept.
It must pass SPICE, ERC, and bench bring-up before it is connected to the production
ESP32-S3 board.

For the user's current hand-wired, non-PCB target, use `BENCH_PURCHASE_LIST.md` as
the authoritative component and wiring profile. It replaces the PCB-oriented DAC,
reference-divider, and fixed uncommon resistor implementation below with a DAC
evaluation board, direct 1.25 V reference, adapters, and eight multiturn trimmers;
the weight mapping, TIA values, limits, and sign convention remain unchanged.

## 1. Function and sign convention

The board implements the binary classifier margin

```
m = sum(i=0..7) x[i] * (w_head[i] - w_headless[i])
```

with two passive conductance columns:

```
Gdiff[i] = Gplus[i] - Gminus[i] = KG * d[i]
d[i]     = w_head[i] - w_headless[i]
```

The two OPA2320 transimpedance channels hold `SUM_P` and `SUM_N` at `VCM =
1.250 V`. With `VINA[i] >= VCM`:

```
VOUT_P = VCM - RF * sum((VINA[i] - VCM) * Gplus[i])
VOUT_N = VCM - RF * sum((VINA[i] - VCM) * Gminus[i])
VMARGIN = VOUT_N - VOUT_P
        = RF * sum((VINA[i] - VCM) * (Gplus[i] - Gminus[i]))
```

Therefore `VMARGIN > 0` means `head`; `VMARGIN < 0` means `headless`.
The ADS1115 reads `AIN0=VOUT_N` and `AIN1=VOUT_P`, so its differential
conversion `AIN0-AIN1` has the same sign as the software margin.

## 2. Fixed electrical limits

| Item | Rev A value | Allowed tolerance / note |
|---|---:|---|
| Analog supply, `3V3_A` | 3.3 V | 3.20 to 3.40 V; low-noise LDO preferred |
| Digital I/O supply | 3.3 V | Common ground with ESP32-S3 |
| Precision reference, `VREF2V5` | 2.500 V | ADR4525, 0.1% minimum target |
| TIA virtual ground, `VCM` | 1.250 V | Buffered half-reference; calibrate measured value |
| DAC output range used | 1.250 to 2.250 V | Never command above 2.30 V in Rev A firmware |
| Feature input span | 0 to 1.000 V above VCM | Full uint8 activation 0 to 255 |
| TIA feedback resistor | 2.49 kOhm | 0.1%, 25 ppm/degC or better, matched pair preferred |
| TIA feedback capacitor | 22 pF | C0G/NP0; fit 10/22/47 pF options during bring-up |
| ADC differential PGA | +/-2.048 V | ADS1115 AIN0-AIN1 |
| ADC initial data rate | 860 SPS | Average 16 conversions after analog settling |
| Target analog settling | <=100 us | Verify on scope; firmware starts conservatively at 500 us |

Absolute maximum policy: no analog pin may be driven below GND or above `3V3_A`.
Add 100 ohm series resistors on the two ADC inputs and optional unpopulated 1 nF
C0G capacitors at the ADC side. Do not add capacitance directly to either TIA
summing junction.

## 3. Digital-to-analog feature mapping

The TFLM feature output is signed int8 with zero point -128 and scale
0.026226934045553207. Define the nonnegative activation code:

```
u[i] = clamp(int(feature_q[i]) + 128, 0, 255)
```

Rev A deliberately maps the entire possible code range, not only the observed
camera range:

```
VINA[i] = VCM + 1.000 V * u[i] / 255
DAC_code[i] = round(VINA[i] / 2.500 V * 65535)
```

Nominal DAC codes are 32768 at zero activation and 58982 at activation 255.
Write all eight AD5676R input registers first, then assert LDAC so that all rows
change together.

A 1000-frame live capture on 2026-08-12 observed maxima `[0, 59, 106, 57, 0,
40, 46, 75]`. Those data are useful for typical-signal estimates only. All
component stress and saturation checks below use `[255,...,255]`.

## 4. Weight-to-conductance mapping

```
GBASE = 10.000 uS             (100.000 kOhm)
KG    = 72.946093918 uS/weight
Gplus = GBASE + KG * max(d, 0)
Gminus= GBASE + KG * max(-d, 0)
```

| i | d = head-headless | RPLUS target | RMINUS target | Active sign |
|---:|---:|---:|---:|---|
| 0 | -0.203777641 | 100.000 k | 40.217 k | minus |
| 1 | -0.583999455 | 100.000 k | 19.011 k | minus |
| 2 | -0.730524421 | 100.000 k | 15.801 k | minus |
| 3 | +1.162977517 | 10.545 k | 100.000 k | plus |
| 4 | -0.864532858 | 100.000 k | 13.687 k | minus |
| 5 | +1.233787790 | 10.000 k | 100.000 k | plus |
| 6 | -0.987091716 | 100.000 k | 12.195 k | minus |
| 7 | -1.125553906 | 100.000 k | 10.857 k | minus |

Use 0.1% thin-film parts. Exact targets may be made from two series 0.1% parts;
the as-built resistance of every position must be measured with the board
unpowered and stored in calibration metadata. Software expectations must use
the measured conductances, not the printed nominal values.

## 5. Worst-case analysis

At all eight inputs equal to 2.250 V (`VINA-VCM = 1.000 V`):

```
sum(Gplus)  = 254.835 uS
sum(Gminus) = 407.928 uS
Iplus       = 254.835 uA
Iminus      = 407.928 uA
VOUT_P      = 1.250 - 2490*254.835u = 0.615 V
VOUT_N      = 1.250 - 2490*408.028u = 0.234 V
```

Both outputs remain inside the ADS1115 absolute input range and above the
OPA2320 lower rail. Each DAC channel sees at most about 110 uA resistive load.
The maximum theoretical differential magnitude produced by the all-maximum
vector is below 0.8 V, inside the ADS1115 +/-2.048 V differential PGA range.

The ideal relation to the float-model margin is:

```
VMARGIN = RF * KG * (1 V / 255) * sum(u[i] * d[i])
software_margin = feature_scale * sum(u[i] * d[i])
VMARGIN/software_margin = 0.02715 V per software-logit unit (nominal)
```

The classifier shall use calibrated sign and a guard band, not the nominal gain.

## 6. Circuit blocks and required parts

1. `U1 AD5676R`: eight-channel 16-bit SPI DAC, gain=1, external 2.500 V
   reference, simultaneous LDAC update.
2. `U2 ADR4525`: 2.500 V reference powered from `3V3_A`; 100 nF plus 1 uF
   local decoupling as required by its data sheet.
3. `U3 OPA320`: buffer for a 10 k/10 k reference divider, producing `VCM`.
   Divider parts are 0.1% and the lower part has 100 nF in parallel.
4. `U4 OPA2320`: dual TIA. Both channels share package, reference, RF value,
   layout geometry, and thermal environment.
5. `U5 ADS1115`: differential margin ADC. AIN0=`VOUT_N`, AIN1=`VOUT_P`;
   AIN2 and AIN3 are reserved for optional direct diagnostics.
6. Sixteen thin-film weight resistors listed in section 4.
7. `RF_P`, `RF_N`: 2.49 k, 0.1%; `CF_P`, `CF_N`: 22 pF C0G.
8. Every IC supply pin: 100 nF local ceramic. DAC/reference/ADC blocks also
   receive 1 uF local bulk decoupling. `3V3_A` entry receives 10 uF.

Vendor facts used for selection:

- AD5676R: octal 16-bit SPI DAC, internal/external 2.5 V reference support,
  2.7 to 5.5 V supply, simultaneous update capability:
  https://www.analog.com/en/products/ad5676r.html
- OPA2320: 1.8 to 5.5 V RRIO, 20 MHz GBW, maximum 0.15 mV offset:
  https://www.ti.com/product/OPA2320
- ADS1115: four-input multiplexed 16-bit delta-sigma ADC, differential mode,
  programmable gain, up to 860 SPS:
  https://www.ti.com/product/ADS1115
- ADR4525: precision 2.5 V reference, 3 to 15 V input:
  https://www.analog.com/en/products/adr4525.html

Exact orderable suffixes and footprints are intentionally not frozen until the
schematic is transferred to the chosen PCB CAD tool and local stock is checked.

## 7. Connector and net contract

| Net | Direction | Description |
|---|---|---|
| `5V_IN` | input | Board input; feed a low-noise 3.3 V analog LDO |
| `3V3_A` | internal | Analog rail for DAC, reference, op amps, ADC |
| `GND` | common | Single reference shared with ESP32 |
| `SPI_SCLK` | input | AD5676R clock |
| `SPI_MOSI` | input | AD5676R data |
| `DAC_SYNC_N` | input | AD5676R chip select |
| `DAC_LDAC_N` | input | Simultaneous output latch |
| `DAC_RESET_N` | input | Hardware reset; pull up 10 k |
| `I2C_SCL/SDA` | bidirectional | ADS1115 interface; 4.7 k pull-ups to ESP I/O rail |
| `ALERT_N` | output | Optional ADC-ready interrupt |
| `VINA0..7` | analog | DAC row voltages; expose test points |
| `SUM_P/SUM_N` | analog | Sensitive virtual-ground summing nodes; test pad only |
| `VOUT_P/VOUT_N` | analog | TIA outputs and ADC inputs |
| `VCM/VREF2V5` | analog | Reference test points |

## 8. PCB constraints

- Four-layer board preferred: solid ground plane, short summing nodes, analog
  supply plane/island, signals on outer layers.
- Place all 16 weights symmetrically between DAC rows and the two TIA inputs.
- Place OPA2320, RF, and CF within a few millimetres; no vias on summing nodes.
- Keep SPI edges and ESP32 clock traces away from `SUM_P`, `SUM_N`, `VCM`, and
  the ADC inputs.
- Join analog and digital ground through one uninterrupted ground plane; do not
  create a long split-ground return path.
- Provide 0-ohm isolation links between DAC rows and the resistor array so every
  row can be tested independently.
- Guard high-impedance summing-node copper with VCM where practical.

## 9. Bring-up sequence and pass criteria

1. Populate only power, ADR4525, divider, and OPA320. Verify 2.500 V and
   1.250 V, each within 0.2%, stable, and free of oscillation.
2. Populate DAC. Sweep every channel from 1.250 to 2.250 V into a dummy 10 k
   load. Record offset and gain.
3. Populate OPA2320 with RF/CF but no weight resistors. Verify both outputs equal
   VCM and noise is below 2 mV p-p over the intended bandwidth.
4. Populate one differential row. Sweep it and verify the expected sign and
   linearity before populating all rows.
5. Populate all weights. Measure as-built values, then run one-hot vectors for
   all eight rows to estimate the physical `d_hat[8]`.
6. Run at least 1000 saved feature vectors. Initial proof-of-concept acceptance:
   output correlation >=0.99, classification agreement >=99.9%, no saturation.
7. Run at least 10,000 live frames and one hour after calibration. Production
   candidate requires 100% agreement outside a separately specified low-margin
   guard band.

Do not connect motors during initial analog characterization. Repeat the final
test with motors operating to quantify conducted and radiated interference.
