; anticline: Qidi Plus 4 start (owner, 2026-12-11): QIDI's PRINT_START macro, then a long front purge line
; PRINT_START (on the printer) homes, levels, wipes and heats; the purge stays inside the purge_line keep-out
PRINT_START BED=[bed_temperature_initial_layer_single] HOTEND=[nozzle_temperature_initial_layer] CHAMBER=[chamber_temperature] EXTRUDER=0
SET_PRINT_STATS_INFO TOTAL_LAYER=[total_layer_count]
M83
M140 S[bed_temperature_initial_layer_single]
M104 S[nozzle_temperature_initial_layer]
M141 S[chamber_temperature]
M109 S[nozzle_temperature_initial_layer]
G90
G0 X15 Y3 Z5 F12000
G0 Z0.3 F600
G1 X290 Y3 E20 F1500 ; purge pass 1 (275 mm)
G1 Y4.5 E0.3 F1500
G1 X15 Y4.5 E20 F1500 ; purge pass 2
G1 Z2 F600
