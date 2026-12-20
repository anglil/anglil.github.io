#!/usr/bin/env python3
"""Finalize global ERA5 climatology at native 0.25 deg -> quantized b64-gzip parts.
Bands: 720 lat x 1440 lon, lat band i=[90-.25i,90-.25(i+1)], lon band j=[-180+.25j,-180+.25(j+1)].
Value: nearest ERA5 grid point to band centre (lat 89.75-.25i; lon -179.75+.25j, wrapping to 180).
Layout [metric][month][lat][lon] uint8; hours=q*3 monthly, ghi=q*0.04.
"""
import os,json,gzip,base64
import numpy as np
os.chdir(os.path.dirname(os.path.abspath(__file__)))
YEARS=[2020,2021,2022]
acc=None;counts=np.zeros(12,dtype=np.int64)
for y in YEARS:
 d=np.load(f'global_era5_{y}.npz'); acc=d['acc'].astype(np.float64) if acc is None else acc+d['acc'];counts+=d['counts']
clim=np.empty_like(acc);clim[:3]=acc[:3]/len(YEARS);clim[3]=acc[3]/counts[None,:,None,None]*24/1000
# lat rows source idx1..720 (89.75..-90); lon source cols for -179.75..180: idx 721..1439,0..720
lon_idx=list(range(721,1440))+list(range(0,721))
out=clim[:,:,1:721,:][:,:,:,lon_idx]
assert out.shape==(4,12,720,1440),out.shape
q=np.empty(out.shape,dtype=np.uint8);q[:3]=np.clip(np.round(out[:3]/3),0,255);q[3]=np.clip(np.round(out[3]/0.04),0,255)
# west-neighbour delta encoding (mod 256) before gzip: ~13% smaller;
# page reconstructs by cumulative sum along each row.
enc=q.copy();enc[:,:,:,1:]=(q[:,:,:,1:].astype(int)-q[:,:,:,:-1].astype(int))%256
raw=enc.tobytes();gz=gzip.compress(raw,compresslevel=9);b64=base64.b64encode(gz).decode()
print('cells',720*1440,'raw MB',len(raw)/1e6,'gz MB',len(gz)/1e6,'b64 MB',len(b64)/1e6)
# split into <=1.5MB parts (connector 413 limit learned Dec20)
parts=[b64[i:i+1500000] for i in range(0,len(b64),1500000)]
for i,p in enumerate(parts):open(f'global025_data.b64.part{i}','w').write(p)
print('parts',len(parts),[len(p) for p in parts])
open('global025_parts.json','w').write(json.dumps({'parts':len(parts),'raw_bytes':len(raw),'gz_bytes':len(gz),'b64_bytes':len(b64)}))
def cell(lat,lon):
 return min(719,max(0,int((90-lat)/0.25))),min(1439,max(0,int((lon+180)/0.25)))
def vals(lat,lon):
 i,j=cell(lat,lon);r={'cell_lat':round(89.875-0.25*i,3),'cell_lon':round(-179.875+0.25*j,3)}
 for mi,name in enumerate(['strict','clearish','sun']):
  r[name+'_annual_h']=round(float(out[mi,:,i,j].sum()));r[name+'_monthly_h']=[round(float(x)) for x in out[mi,:,i,j]]
 r['ghi_annual']=round(float(np.average(out[3,:,i,j],weights=[31,28.25,31,30,31,30,31,31,30,31,30,31])),2);return r
CITIES={'San Francisco':(37.77,-122.42),'Walnut Creek':(37.91,-122.06),'Los Angeles':(34.05,-118.24),'Phoenix':(33.45,-112.07),'New York':(40.71,-74.01),'London':(51.51,-0.13),'Paris':(48.86,2.35),'Berlin':(52.52,13.41),'Madrid':(40.42,-3.70),'Rome':(41.90,12.50),'Cairo':(30.04,31.24),'Tokyo':(35.68,139.69),'Sydney':(-33.87,151.21),'Perth':(-31.95,115.86),'Singapore':(1.35,103.82),'Reykjavik':(64.15,-21.94),'Atacama (Calama)':(-22.46,-68.93),'Sahara (Tamanrasset)':(22.79,5.52),'Yuma':(32.69,-114.62)}
stats={'years':YEARS,'grid_deg':0.25,'source_grid_deg':0.25,'cells':720*1440,'cities':{k:vals(*v) for k,v in CITIES.items()}}
for mi,name in enumerate(['strict','clearish','sun']):
 annual=out[mi].sum(axis=0);i,j=np.unravel_index(np.argmax(annual),annual.shape)
 stats[name+'_max']={'h':round(float(annual[i,j])),'lat':round(89.875-0.25*int(i),3),'lon':round(-179.875+0.25*int(j),3)}
 sub=annual.copy();sub[:40]=1e9;sub[-40:]=1e9;i,j=np.unravel_index(np.argmin(sub),sub.shape)
 stats[name+'_min_nonpolar']={'h':round(float(sub[i,j])),'lat':round(89.875-0.25*int(i),3),'lon':round(-179.875+0.25*int(j),3)}
ghi=np.average(out[3],axis=0,weights=[31,28.25,31,30,31,30,31,31,30,31,30,31]);i,j=np.unravel_index(np.argmax(ghi),ghi.shape)
stats['ghi_max']={'kwh_m2_day':round(float(ghi[i,j]),2),'lat':round(89.875-0.25*int(i),3),'lon':round(-179.875+0.25*int(j),3)}
json.dump(stats,open('global025_stats.json','w'),indent=1)
for k,v in stats['cities'].items():print(k,v['strict_annual_h'],v['sun_annual_h'],v['ghi_annual'])
print({k:stats[k] for k in stats if k.endswith('_max') or k.endswith('_min_nonpolar')})
np.save('global_clim_025.npy',out.astype(np.float32))
