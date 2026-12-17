# Take reference geography from GeoSampa and measure in EPSG:31983

Corridors, subprefectures and districts come from the São Paulo city GeoSampa WFS (CC BY-SA 4.0, credited in the README), and the scope is the city of São Paulo only. GeoSampa publishes natively in SIRGAS 2000 / UTM 23S (EPSG:31983), the projection used for every distance and speed, so the layers need no reprojection and districts join to subprefectures by code. The IBGE alternative has no subprefectures and only offers districts in a 237 MB national file.

## Considered Options

- Exclusive bus lanes (`faixa_onibus`, about 7,400 segments) were left for V2 to keep the spatial join and quality rules small in V1.
