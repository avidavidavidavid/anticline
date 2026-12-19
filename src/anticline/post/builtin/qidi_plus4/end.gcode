; anticline: Qidi Plus 4 end (owner, 2026-12-11): QIDI's end, keeping the filament loaded, then the PRINT_END macro
M141 S0
M140 S0
G1 E-3 F1800
{if max_layer_z + 3 > 280}
G0 Z280 F600
{else}
G0 Z{max_layer_z + 3} F600
{endif}
G0 X90 Y290 F12000
M104 S0
PRINT_END
