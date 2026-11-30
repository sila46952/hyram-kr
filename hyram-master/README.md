# Hydrogen Plus Other Alternative Fuels Risk Assessment Models (HyRAM+)
The Hydrogen Plus Other Alternative Fuels Risk Assessment Models (HyRAM+) toolkit integrates deterministic and probabilistic models for quantifying accident scenarios, predicting physical effects, and characterizing the impact on people from hydrogen and other alternative fuels.

Additional descriptions, documentation, and installation files can be found at https://hyram.sandia.gov/.

## Copyright and License
The copyright language is available in the [COPYRIGHT](./COPYRIGHT.txt) file.
The license, as well as terms and conditions, are available in the [COPYING](./COPYING.txt) file.

## Contributing
The application comprises a frontend GUI and a backend package, both written in Python.
Anyone who wants to contribute to the development of the open-source HyRAM+ project should refer to the details in the [CONTRIBUTING](./CONTRIBUTING.md) document.

## Documentation
The HyRAM+ Technical Reference Manual (available at https://hyram.sandia.gov) contains descriptions of the models and calculations used within HyRAM+. It also contains references to the original works that these models and calculations are based on.

The HyRAM+ User Guide (available at https://hyram.sandia.gov) contains details and examples on how to use the HyRAM+ software through an older graphical user interface (GUI). This document explains how to use the software interface, rather than specifics on the models and calculations themselves. While there have been many changes to the current HyRAM+ version of the code, many of the examples are still applicable even though the User Guide is based on the previous version; a new version of the User Guide will be published in the future.

## Repository Layout
The HyRAM+ repository includes both the frontend GUI and the backend package.
Source code is organized in directories in the git repository in the following directory structure:
```
├───gui
├───src
|   └───hyram
|       ├───phys
|       ├───qra
|       └───utilities
└───tests
    ├───gui
    └───hyram
        ├───phys
        ├───qra
        └───validation
```

* `gui` - Code and resources for developing the Qt-based graphical user interface and building installers for Windows and macOS.
* `src/hyram` - Python package of HyRAM+ tools including physics, quantitative risk assessment, and miscellaneous utilities.
    * Additional information on the usage and development of the HyRAM+ Python module can be found in the [README](./src/hyram/README.md) of that directory.
* `tests` - Tests of the project source code to verify calculations and functionality.
* `tests/gui` - Tests for the GUI models and state functionality.
* `tests/hyram` - Tests for the HyRAM+ Python package including physics, risk assessment, and physics validation.

## HyRAM-KR RC blast-wall M4--M7

The `hyram.rc_wall` package preserves the existing HyRAM+ BST -> M1 -> M2 ->
M3 load chain and adds a traceable structural branch:

```text
M3 reflected wall pressure ---------------------+
                                                  +-> M6 nonlinear SDOF -> M7
wall/design -> M4 constitutive laws -> M5 M-kappa+
```

M4 supplies fiber stress from strain and material strain rate. M5 enforces
plane sections and axial equilibrium, generates independent positive and
negative moment-curvature branches, and maps those branches to the nonlinear
generalized resistance `R(u)`. M6 integrates
`m_e*u_ddot + c_e*u_dot + R(u) = F_e(t)` with Newmark average acceleration and
continues into free response. M7 keeps PDC rotation damage, material events,
and UFC shear checks as distinguishable outputs.

### Supported baseline geometry

The high-level configuration currently supports a fixed-free cantilever,
including the 2.0 m high, 0.20 m thick, 1.0 m unit strip with 30 MPa concrete
and D13@300 SD400 longitudinal bars at both faces. Geometry-derived quantities
(bar area per strip, layer coordinates, effective depth) are automated.
Mander-compatible `E_c`, fib `f_ctm`, `f_cm`, and `G_F` equations are also
computed with source metadata. Numerical fiber count, curvature range and time
step are solver controls, not design-code values.

### Inputs that are deliberately not guessed

`derive_wall_configuration()` returns `PARTIAL` until traceable values or an
explicit project model are provided for:

- the localization/crack-band length used to map crack opening to strain;
- steel ultimate strength, hardening mapping, and fracture strain;
- concrete ultimate strain and its adopted official source;
- concrete density and damping ratio;
- strain-rate mode (or a coupled rate-dependent solver);
- expected concrete/steel strengths including applicable SIF for PDC RI;
- the PDC reinforcement category and UFC shear data/critical sections.

The default low-level behavior is therefore not a hidden material calibration.
An explicit `STRAIN_RATE_INDEPENDENT` mode is available for quasi-static
section properties. Malvar's steel DIF equation is implemented, but the current
precomputed M-kappa architecture rejects rate-dependent M6 runs with
`RATE_COUPLING_NOT_AVAILABLE`. Concrete DIF is not supplied until one exact,
applicable source formulation is selected and verified.

### Fracture regularization

The canonical M4 tension-softening law is stress versus crack opening,
`sigma(w)`, with `w_c=2G_F/f_t`. M5 must pass an externally justified
localization length for strain-to-opening mapping. Fiber thickness, wall
thickness, and Hillerborg material characteristic length are not silently used
as the localization length.

### M7 interpretation

Only PDC TR-06-08 dated 23 April 2025 is accepted by the built-in PDC lookup.
For the explicitly confirmed conventional-bars-at-each-face/no-shear category,
Table 4-1 rotation limits are used. Ductility is diagnostic, not a governing
PDC Table 4-1 criterion. `RI_nominal` uses nominal strengths; `RI_PDC` is not
reported unless expected strengths including applicable SIF and a source ID
are supplied. DIF is excluded from RI. Steel yield/rupture, concrete crushing,
diagonal tension, and direct shear remain explicit failure states unless a
versioned project mapping policy is supplied.

### Numerical verification and limitations

M5 uses automatic axial-strain bracketing and reports bracket failure rather
than forcing a root. Fiber and curvature refinements use project numerical
criteria of 1%. M6 checks `dt <= min(t_r/20,T_n/100)` and a 2% displacement
change under time-step halving. These are numerical project criteria, not
design provisions. Only a fixed-free, one-way cantilever strip is currently
supported; slabs, two-way walls, simply supported walls, clearing/diffraction,
and fully coupled material strain-rate response are outside the implementation.

See [VALIDATION_REPORT.md](./VALIDATION_REPORT.md) for equation-level sources,
test results, convergence values, and unresolved decisions.

### References to cite for the structural branch

- Mander, Priestley, and Park (1988), *Journal of Structural Engineering*.
- fib, *Model Code for Concrete Structures 2010*.
- Hillerborg, Modéer, and Petersson (1976), *Cement and Concrete Research*.
- Bažant and Oh (1983), *Materials and Structures*.
- Malvar (1998), *ACI Materials Journal*, DOI 10.14359/403.
- Newmark (1959), *Journal of the Engineering Mechanics Division*.
- PDC TR-06-08, 23 April 2025.
- UFC 3-340-02, 5 December 2008, Change 2.

### Opt-in research calculation and individual figures

Read `RESEARCH_SOURCE_AUDIT.md` before using the research profile. It explicitly
uses rate-independent strengths and zero viscous damping, not a cyclic damage
model or an as-built design certificate. The primary full Malvar equation text
and consolidated UFC Change2 technical text have not been fully verified;
the research profile does not use Malvar DIF.

From this repository in PowerShell, set
`$env:PYTHONPATH="$PWD\gui\src;$PWD\src"` and run:

```text
python tools/run_rc_research.py --distance 5 --curvature-range-scale 2 --output output/rc_research_5m_extended
```

The curvature-range multiplier extends the numerical search, not the concrete
or steel strain limits. Incomplete results cannot be exported as final figures.
Converged response checkpoints can be finished with the identical physical
profile by `tools/resume_rc_materials.py DIRECTORY --workers 8`. Only trust
locally generated pickle files. Worker count changes scheduling only; no time
points or section queries are omitted.

Use `tools/render_rc_results.py DIRECTORY` to render completed calculation
objects. Export includes individual scientific plots, an M7 table and
`result_dashboard.png`. Branch-specific M5 markers and signed/absolute M6
extrema come directly from calculation objects. The R(u) backbone is queried
from M5 M-kappa; the chronological response path is not a hysteresis model.

### Canonical module roles and contracts

See [M1–M7 role and output contract](src/hyram/rc_wall/README.md).
External HyRAM+ BST supplies selected-distance peak/impulse to M1 (validation
and result processing), then M2 generates incident pressure and M3 transforms
each time point to wall reflected pressure. In parallel, M5 calls M4 for fiber
stress and generates separate signed M-kappa branches. M3 pressure and the
M5-derived R(u) feed M6 dynamics; M7 reads the resulting material histories and
chord rotation. Research baseline: `STRAIN_RATE_INDEPENDENT` (DIF=1), zeta=0.
