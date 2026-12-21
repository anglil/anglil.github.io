#!/usr/bin/env python3
"""Combine domain tile indexes into varres_index.json for the page.
Precedence order in list: native CONUS, native MSG, ratio downscale.
Beta from Bay Area within-cell regression (estimate_beta_bayarea.py):
strict .20 clearish .13 sun .14 ghi .11 (logR only); refit on native
domains when available and update here."""
import json, os
os.chdir(os.path.dirname(os.path.abspath(__file__)))
domains=[]
specs=[
 ('tiles_conus_index.json',dict(id='conus',dir='tiles_conus',kind='native',planes=48,minZoom=6,
   label='NSRDB GOES CONUS native pixel sampled on 0.06° grid (~6.7 km patch), 2020, strict=cloud_type Clear; GHI ERA5-downscaled.')),
 ('tiles_msg_index.json',dict(id='msg',dir='tiles_msg',kind='native',planes=48,minZoom=5,
   label='NSRDB MSG/Meteosat native pixel sampled on 0.12° grid (~13 km patch), 2020–2022, strict=cloud_type Clear; GHI ERA5-downscaled.')),
 ('tiles_ratio_index.json',dict(id='ratio',dir='tiles_ratio',kind='ratio',planes=12,minZoom=5,res=0.1,tileDeg=2,cells=20,
   label='Downscaled ERA5 0.25° → 0.1° (~11 km patch) with TerraClimate radiation-ratio texture — modeled, not observed; 2020–2022.')),
]
for fn,extra in specs:
    if not os.path.exists(fn):
        print('missing',fn); continue
    idx=json.load(open(fn))
    d=dict(extra)
    d['res']=extra.get('res',idx.get('res_deg'))
    d['tileDeg']=extra.get('tileDeg',idx.get('tile_deg'))
    d['cells']=extra.get('cells',idx.get('cells',round(d['tileDeg']/d['res'])))
    d['tiles']=idx['tiles']; d['source']=idx.get('source'); d['years']=idx.get('years')
    d['stats']=idx.get('stats')
    domains.append(d)
    print(d['id'],len(d['tiles']),'tiles res',d['res'],'tileDeg',d['tileDeg'],'cells',d['cells'])
out={'domains':domains,'beta':{'strict':0.20,'clearish':0.13,'sun':0.14,'ghi':0.11},
     'algorithm':'Variable resolution: native NSRDB lattice where geostationary domain exists (CONUS 0.06deg, MSG 0.12deg), covariate ratio downscaling of ERA5 to 0.1deg elsewhere on land, ERA5 0.25deg backbone ocean/poles/fallback. No interpolated detail presented as observed; hover labels source/resolution/native-vs-modeled.'}
json.dump(out,open('varres_index.json','w'))
print('wrote varres_index.json',os.path.getsize('varres_index.json'))
