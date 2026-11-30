"""Default component inventories used by the QRA model.

The species-specific dictionaries are the upstream HyRAM 6.1 defaults. The
separate HyRAM-KR helper preserves the application scenario defaults used by
the GUI; those scenario values must not replace the library QRA defaults.
"""


h2_gas_component_counts = {
    'compressor': 1,
    'vessel': 2,
    'filter': 3,
    'hose': 1,
    'joint': 43,
    'pipe': 30,
    'valve': 7,
    'instrument': 5,
}

h2_liquid_component_counts = {
    'vessel': 1,
    'flange': 8,
    'hose': 1,
    'pipe': 30,
    'valve': 44,
}

ch4_gas_component_counts = {
    'compressor': 1,
    'vessel': 2,
    'filter': 3,
    'hose': 1,
    'joint': 43,
    'pipe': 30,
    'valve': 7,
    'instrument': 5,
    'exchanger': 1,
}

ch4_liquid_component_counts = {
    'vessel': 1,
    'flange': 8,
    'hose': 1,
    'pipe': 30,
    'valve': 44,
    'exchanger': 1,
}

c3h8_gas_component_counts = {
    'compressor': 1,
    'vessel': 1,
    'filter': 2,
    'flange': 8,
    'hose': 1,
    'pipe': 30,
    'valve': 44,
}

c3h8_liquid_component_counts = c3h8_gas_component_counts


_HYRAM_KR_H2_GAS_COUNTS = {
    'compressor': 1,
    'vessel': 1,
    'filter': 1,
    'hose': 1,
    'joint': 35,
    'pipe': 5,
    'valve': 7,
    'instrument': 3,
}

_HYRAM_KR_H2_LIQUID_COUNTS = {
    'compressor': 1,
    'vessel': 1,
    'filter': 1,
    'hose': 1,
    'joint': 19,
    'pipe': 5,
    'valve': 7,
    'instrument': 3,
}


def get_component_counts_for_species(species, saturated_phase=None):
    """Return a copy of the upstream default inventory for a fuel/phase."""
    if not isinstance(species, str):
        raise TypeError('Default component counts require a pure-fuel string')

    species = species.lower()
    saturated = saturated_phase in ('gas', 'liquid')

    if species in ('h2', 'hydrogen'):
        counts = h2_liquid_component_counts if saturated else h2_gas_component_counts
    elif species in ('ch4', 'methane'):
        counts = ch4_liquid_component_counts if saturated else ch4_gas_component_counts
    elif species in ('c3h8', 'propane'):
        counts = c3h8_liquid_component_counts if saturated else c3h8_gas_component_counts
    else:
        raise ValueError(
            "Species not recognized. Valid entries are 'hydrogen', "
            "'methane', or 'propane'."
        )
    return counts.copy()


def get_hyram_kr_h2_component_counts(saturated_phase=None):
    """Return the HyRAM-KR GUI hydrogen-scenario inventory.

    These application defaults are scenario assumptions, not species-level
    leak-frequency defaults. Keeping this API separate prevents them from
    contaminating the upstream QRA default and uncertainty paths.
    """
    counts = (
        _HYRAM_KR_H2_LIQUID_COUNTS
        if saturated_phase in ('liquid', 'sat_liquid', 'liq')
        else _HYRAM_KR_H2_GAS_COUNTS
    )
    return counts.copy()


def get_component_count(component, species, saturated_phase=None):
    """Return one upstream default component count with a clear error."""
    component_counts = get_component_counts_for_species(species, saturated_phase)
    try:
        return component_counts[component]
    except KeyError as exc:
        raise KeyError(
            f"{component} is not included in default component counts for "
            f"'{species}' species and '{saturated_phase}' saturated phase."
        ) from exc
