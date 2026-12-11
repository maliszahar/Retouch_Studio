# Donetsk geography sources and limitations

- Elevation: [ETOPO10](https://github.com/g2e/etopo10), derived from NOAA ETOPO1 using a 20 km median filter. Copyright © 2017 Garrett Euler, MIT license: https://github.com/g2e/etopo10/blob/master/LICENSE. The source NOAA ETOPO1 is described at https://doi.org/10.7289/V5C8276M. The 10 arc-minute samples are bilinearly interpolated; this is coarse regional relief, not detailed local topography. Heights are visually scaled by 0.12.
- Roads and rivers: [Natural Earth 1:10m vectors](https://github.com/nvkelso/natural-earth-vector), public domain. The road and river centerlines are clipped to the Natural Earth Donetsk boundary and simplified. This is not a complete, up-to-date road or river network.
- The boundary is from Natural Earth and is a visualization, not an authoritative or current territorial claim. It does not yet constrain gameplay.
- The underlying landscape texture and tree locations are **illustrative**, not real forest-cover data. Trees are seeded from the existing illustrated texture. Do not interpret them as actual forests.

To rebuild: obtain `etopo10.bin` from the ETOPO10 repository and `ne_10m_roads.geojson` and `ne_10m_rivers_lake_centerlines.geojson` from Natural Earth. Install Python Shapely and ImageMagick, then run:

```
python3 tools/build_geography.py etopo10.bin ne_10m_roads.geojson ne_10m_rivers_lake_centerlines.geojson
```

The output is `assets/donetsk-geography.json`, its browser JS wrapper, and `assets/donetsk-transport.png`. Inputs are not redistributed here.
