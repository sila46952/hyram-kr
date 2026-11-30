"""Current-case free-field BST contours; not a shielding or injury model."""
from pathlib import Path
import json
import math
import numpy as np


def scenario_data(bst_model, release_pressure_pa, wall_distance_m, wall_width_m,
                  thresholds_pa=(6900., 17000., 83000.)):
    values = (release_pressure_pa, wall_distance_m, wall_width_m,
              bst_model.energy, bst_model.ambient_pressure)
    if not all(math.isfinite(float(v)) and float(v) > 0 for v in values):
        raise ValueError('Scenario requires finite positive current-case inputs')
    suffix = str(bst_model.mach_flame_speed)
    table = bst_model.scaled_peak_overpressure_data
    x = np.asarray(table['scaled_distance_Mf'+suffix], dtype=float)
    p = np.asarray(table['scaled_overpressure_Mf'+suffix], dtype=float)
    scale = (bst_model.energy / bst_model.ambient_pressure)**(1/3)
    radii = []
    for threshold in thresholds_pa:
        if not math.isfinite(threshold) or threshold <= 0:
            raise ValueError('Invalid overpressure threshold')
        target = threshold / bst_model.ambient_pressure
        crossings = []
        for i in range(len(x)-1):
            if min(p[i], p[i+1]) <= target <= max(p[i], p[i+1]):
                if p[i] == p[i+1]:
                    crossings.append(max(x[i], x[i+1]))
                else:
                    crossings.append(x[i]+(target-p[i])*(x[i+1]-x[i])/(p[i+1]-p[i]))
        radii.append(dict(threshold_pa=threshold,
                          radius_m=float(max(crossings)*scale) if crossings else None,
                          status='OK' if crossings else 'OUTSIDE_BST_TABLE'))
    return dict(release_pressure_pa=float(release_pressure_pa),
                wall_distance_m=float(wall_distance_m), wall_width_m=float(wall_width_m),
                explosion_energy_j=float(bst_model.energy),
                origin='M1 explosion origin; not release point',
                scope='Free-field incident overpressure; no wall shielding or damage prediction',
                radii=radii)


def write_scenario_plot(bst_model, release_pressure_pa, wall_distance_m,
                        wall_width_m, output_dir, filename_prefix='rc_wall',
                        selected_equipment=None, wall_length_m=None):
    import matplotlib.pyplot as plt
    from matplotlib.patches import Circle
    data = scenario_data(bst_model, release_pressure_pa, wall_distance_m, wall_width_m)
    if wall_length_m is not None:
        wall_length_m = float(wall_length_m)
        if not math.isfinite(wall_length_m) or wall_length_m <= 0:
            raise ValueError('Actual wall length must be finite and positive, or omitted')
    data['wall_length_m'] = wall_length_m
    data['analysis_width_m'] = float(wall_width_m)
    data['selected_equipment'] = selected_equipment
    if selected_equipment:
        if selected_equipment not in ('compressor', 'storage', 'dispenser', 'vehicle'):
            raise ValueError('Invalid equipment selection')
        data['origin'] = 'Selected equipment = release point = assumed explosion origin'
        data['equipment_local_coordinates_m'] = [0., 0.]
        data['wall_local_coordinates_m'] = [float(wall_distance_m), 0.]
    directory = Path(output_dir or '.'); directory.mkdir(parents=True, exist_ok=True)
    path = directory / (filename_prefix+'_scenario.png')
    fig, ax = plt.subplots(figsize=(10, 6))
    try:
        radii = [v['radius_m'] for v in data['radii'] if v['radius_m'] is not None]
        extent = max(radii+[wall_distance_m, (wall_length_m or 0)/2, 1.])*1.15
        for item, color in zip(data['radii'], ('#94a3b8','#f59e0b','#ef4444')):
            r = item['radius_m']; label = f"{item['threshold_pa']/1000:g} kPa"
            if r is not None:
                ax.add_patch(Circle((0,0),r,fill=False,color=color,lw=2,label=f'{label}: R={r:.2f} m'))
            else:
                ax.plot([],[],color=color,label=f'{label}: outside BST table')
        origin_label = (selected_equipment.title()+' / explosion origin' if selected_equipment else 'Explosion origin (M1)')
        ax.plot(0,0,'ks',markersize=8,label=origin_label)
        ax.annotate(origin_label,(0,0),xytext=(10,-24),textcoords='offset points',fontsize=9)
        if wall_length_m is not None:
            ax.plot([wall_distance_m]*2,[-wall_length_m/2,wall_length_m/2],lw=4,color='#243746',
                    label=f'Wall: distance {wall_distance_m:g} m, actual length {wall_length_m:g} m')
        else:
            ax.plot(wall_distance_m,0,marker='|',ms=16,mew=3,color='#243746',linestyle='none',
                    label=f'Wall location: {wall_distance_m:g} m (length not entered; symbol not to scale)')
        ax.set(xlim=(-extent,extent),ylim=(-extent,extent),xlabel='Distance from selected equipment / explosion origin [m]' if selected_equipment else 'Distance from explosion origin [m]',
               ylabel='Lateral distance [m]',title=f'Current BST scenario | Release pressure {release_pressure_pa/1e5:g} bar (absolute)')
        ax.set_aspect('equal');ax.grid(alpha=.2);ax.legend(loc='upper left',bbox_to_anchor=(1.02,1),fontsize=9)
        fig.text(.5,.025,'Free-field overpressure contours only — no wall shielding / no injury or collapse verdict',ha='center',fontsize=9)
        fig.tight_layout(rect=(0,.06,1,1));fig.savefig(path,dpi=160)
    finally:
        plt.close(fig)
    path.with_suffix('.json').write_text(json.dumps(data,indent=2),encoding='utf-8')
    return str(path.resolve())
