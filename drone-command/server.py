#!/usr/bin/env python3
"""LAN server for Drone Command. No third-party packages required."""
import json, math, secrets, threading, time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
rooms = {}
lock = threading.RLock()

TEAMS = ['ally', 'enemy', 'third']
MAPS = {
    'valley': {'bases': [(150,490),(950,150),(500,75)], 'points': [(330,275),(750,420),(570,320)]},
    'desert': {'bases': [(135,500),(965,135),(560,75)], 'points': [(275,300),(805,365),(550,330)]},
    'winter': {'bases': [(165,500),(935,150),(530,75)], 'points': [(340,345),(790,305),(550,470)]},
}
MAPS['donetsk'] = {'bases': [(240,1040),(1960,260),(800,140)], 'points': [(600,600),(1100,420),(1600,660),(1100,940)], 'width':2200, 'height':1300}

def world_size(r):
    definition=MAPS[r['map_id']]
    return definition.get('width',1100), definition.get('height',650)

WEATHER = {'clear'}
AVAILABLE = {'recon': 10, 'bomber': 10, 'medic': 8, 'scout': 1, 'heavy': 1}
ARMOR = {'scout': 4, 'heavy': 24, 'recon': 2, 'bomber': 12, 'medic': 6}
FUEL = {'scout': 1300, 'heavy': 1100, 'recon': 2000, 'bomber': 1500, 'medic': 1400}
COSTS = {'scout': 100, 'heavy': 200, 'recon': 120, 'bomber': 240, 'medic': 180}
STATS = {'scout': (100,72,10,115), 'heavy': (190,48,19,130), 'recon': (75,105,5,105), 'bomber': (130,55,30,140), 'medic': (100,65,0,115)}

def unit(team, kind, x, y, variant=1):
    hp,speed,damage,attack_range=STATS[kind]
    hp += (variant-1)*10; speed -= (variant-1)*2; attack_range += (variant-1)*4
    if kind != 'medic': damage += (variant-1)*2
    return dict(variant=variant, armor=min(45, ARMOR[kind]+variant-1), fuel=FUEL[kind]+(variant-1)*30, max_fuel=FUEL[kind]+(variant-1)*30, upgrading=0, heal=12+(variant-1)*2 if kind=='medic' else 0, id=secrets.token_hex(6), team=team, type=kind, x=x, y=y,
                hp=hp, max=hp, speed=speed, damage=damage, range=attack_range, cool=0, order=None, guard=None, moving=False, facing=0)

def allied(r, a, b):
    return a==b or (r['mode'] != 'ffa' and a in TEAMS[:2] and b in TEAMS[:2])

def new_room(mode='ffa', map_id='valley', weather='clear'):
    if map_id not in MAPS or weather not in WEATHER: raise ValueError('Invalid map or weather')
    positions=MAPS[map_id]['bases']; (ax,ay),(bx,by),(cx,cy)=positions
    return dict(mode=mode, map_id=map_id, weather=weather, tokens=[secrets.token_urlsafe(24), None, 'AI' if mode=='coop' else None], units=[
        unit('ally','scout',ax+60,ay-100),unit('ally','scout',ax+100,ay-55),
        unit('enemy','scout',bx-100,by+60),unit('enemy','scout',bx-55,by+120),
        unit('third','scout',cx-10,cy+45),unit('third','scout',cx+50,cy+55)],
        bases=[dict(team=team,x=x,y=y,hp=1000,max=1000) for team,(x,y) in zip(TEAMS,positions)],
        points=[dict(x=x,y=y,owner=None,hp=300,max=300,level=1) for x,y in MAPS[map_id]['points']], turrets=[], hangars=[], ruins=[],
        events=[], event_seq=0, credits=[600,600,600], levels=[1,1,1], elapsed=0, income=0, last=time.monotonic(), touched=time.monotonic(), winner=None, ai_spawn=0, ai_next_spawn=8, ai_next_plan=0, ai_tactic='capture')

def dist(a,b): return math.hypot(a['x']-b['x'],a['y']-b['y'])

def hit(target, damage):
    target['hp']-=damage*(1-target.get('armor',0)/100)

def mark_retaliation(r, target, attacker):
    if target not in r['units'] or target['hp']<=0 or target['type']=='medic' or allied(r,target['team'],attacker['team']): return
    is_turret=attacker in r['turrets']
    if is_turret: attacker.setdefault('route_id',secrets.token_hex(8))
    origin=(target.get('retaliation') or {}).get('origin')
    if origin is None and not target.get('order') and not target.get('guard'): origin={'x':target['x'],'y':target['y']}
    target['retaliation']={'kind':'turret' if is_turret else 'unit', 'id':attacker['route_id'] if is_turret else attacker['id'], 'until':r['elapsed']+8, 'origin':origin}

def retaliation_target(r,u):
    state=u.get('retaliation')
    if not state: return None
    candidates=r['turrets'] if state['kind']=='turret' else r['units']
    target=next((v for v in candidates if v.get('route_id' if state['kind']=='turret' else 'id')==state['id'] and v['hp']>0 and not allied(r,u['team'],v['team'])),None)
    if not target or r['elapsed']>state['until']:
        u['retaliation']=None
        if state.get('origin') and not u.get('order') and not u.get('guard'):
            u['order']=state['origin'];u['defense_return']=True
        return None
    return target

def record_resource_hit(r, target):
    for i,p in enumerate(r['points']):
        if target is p:
            r['event_seq']+=1
            r['events'].append(dict(id=r['event_seq'], time=r['elapsed'], kind='resource_hit', point_index=i, owner=p['owner']))
            break

def set_rally(r, team, kind, building_id, route):
    if kind=='base':
        target=next((b for b in r['bases'] if b['team']==team and building_id==team and b['hp']>0),None)
    elif kind=='hangar':
        target=next((h for h in r['hangars'] if h['team']==team and h.get('construction_id')==building_id and isinstance(building_id,str) and h['hp']>0),None)
    elif kind=='point':
        target=r['points'][building_id] if type(building_id) is int and 0<=building_id<len(r['points']) and r['points'][building_id]['owner']==team and r['points'][building_id]['hp']>0 else None
    elif kind=='turret':
        target=next((t for t in r['turrets'] if t['team']==team and isinstance(building_id,str) and t.get('route_id')==building_id and t['hp']>0),None)
    else: target=None
    if target is None: raise ValueError('Оберіть власну будівлю')
    if target.get('build_remaining',0)>0: raise ValueError('Дочекайтесь завершення будівництва')
    if not isinstance(route,list) or len(route)>10: raise ValueError('Максимум 10 точок')
    points=[]
    for p in route:
        if not isinstance(p,dict): raise ValueError('Некоректна точка')
        x,y=p.get('x'),p.get('y')
        if type(x) not in (int,float) or type(y) not in (int,float) or not math.isfinite(x) or not math.isfinite(y) or not (0<=x<=world_size(r)[0] and 0<=y<=world_size(r)[1]): raise ValueError('Некоректна точка')
        points.append({'x':x,'y':y})
    target['rally']=points

def apply_rally(u,building):
    u['waypoints']=[{'x':p['x'],'y':p['y']} for p in building.get('rally',[])]
    u['rally_active']=bool(u['waypoints'])
    if u['waypoints']: u['order']=u['waypoints'].pop(0)

def advance_order(u):
    u['order']=u.get('waypoints',[]).pop(0) if u.get('waypoints') else None
    if u['order'] is None: u['rally_active']=False;u['defense_return']=False

def hangar_upgrade(r, team, hangar_id):
    h=next((h for h in r['hangars'] if h['team']==team and h.get('construction_id')==hangar_id and isinstance(hangar_id,str) and h['hp']>0 and h.get('build_remaining',0)<=0),None)
    if not h: raise ValueError('Потрібен свій добудований ангар')
    level=h.get('level',1); cost=level*200; index=TEAMS.index(team)
    if level>=3 or r['credits'][index]<cost: raise ValueError('Максимальний рівень або недостатньо кредитів')
    r['credits'][index]-=cost;h['level']=level+1;h['max']+=150;h['hp']+=150

def assign_cleanup(r,team,drone_id,ruin_id):
    if not isinstance(drone_id,str) or not isinstance(ruin_id,str): raise ValueError('Некоректний запит')
    u=next((u for u in r['units'] if u['id']==drone_id and u['team']==team and u['type']=='medic' and u['variant']==5 and u['hp']>0),None)
    target=next((v for v in r['ruins'] if v.get('id')==ruin_id),None)
    if not u or not target: raise ValueError('Оберіть свій дрон 05 та уламки')
    for v in r['units']:
        if v.get('clear_target')==ruin_id: v['clear_target']=None
    u['clear_target']=ruin_id;u['build_target']=None;u['order']=None;u['guard']=None;u['waypoints']=[];u['rally_active']=False;u['retaliation']=None
    target.setdefault('clean_left',4.0)

def clean_step(r,u,dt):
    target=next((v for v in r['ruins'] if u.get('clear_target') and v.get('id')==u['clear_target']),None)
    if not target:
        u['clear_target']=None;return False
    d=dist(u,target)
    if d>28:
        step=min(d-28,u['speed']*dt);dx=target['x']-u['x'];dy=target['y']-u['y']
        u['x']+=dx/d*step;u['y']+=dy/d*step;u['facing']=math.atan2(dy,dx);u['moving']=step>0;u['fuel']=max(0,u['fuel']-step)
    if dist(u,target)<=28.0001 and u['fuel']>0:
        target['clean_left']=max(0,target.get('clean_left',4.0)-dt)
        if target['clean_left']<=0: r['ruins'].remove(target);u['clear_target']=None
    return True

def record_hangar_hit(r,target):
    if any(target is h for h in r['hangars']):target['last_hit_at']=r['elapsed']

def gate_event(r,h):
    h['door_open_until']=r['elapsed']+1.8;r['event_seq']+=1
    r['events'].append(dict(id=r['event_seq'],time=r['elapsed'],kind='hangar_door',team=h['team'],x=h['x'],y=h['y']))

def launch_builder(r, team):
    index=TEAMS.index(team); b=r['bases'][index]; own=[u for u in r['units'] if u['team']==team and u['hp']>0]
    if b['hp']<=0 or b.get('build_remaining',0)>0: raise ValueError('Головна база недоступна')
    if r['credits'][index]<240 or len(own)>=20: raise ValueError('Недостатньо кредитів або ліміт дронів')
    r['credits'][index]-=240
    new=unit(team,'medic',max(20,min(world_size(r)[0]-20,b['x']+60)),max(20,min(world_size(r)[1]-20,b['y']+50)),5); apply_rally(new,b); r['units'].append(new)

def place_structure(r,team,builder_id,kind,x,y,angle):
    if kind not in ('base','hangar') or type(angle) is not int or not 0<=angle<360: raise ValueError('Некоректна будівля')
    if isinstance(x,bool) or isinstance(y,bool) or not isinstance(x,(int,float)) or not isinstance(y,(int,float)) or not math.isfinite(x) or not math.isfinite(y): raise ValueError('Некоректне місце')
    builder=next((u for u in r['units'] if u['id']==builder_id and u['team']==team and u['type']=='medic' and u['variant']==5 and u['hp']>0),None)
    if not builder or not(60<=x<=world_size(r)[0]-60 and 60<=y<=world_size(r)[1]-60) or dist(builder,{'x':x,'y':y})>180: raise ValueError('Потрібен власний дрон 05 поблизу')
    b=r['bases'][TEAMS.index(team)]; cost=500 if kind=='base' else 300
    if kind=='base' and b['hp']>0: raise ValueError('Можлива лише одна база')
    if r['credits'][TEAMS.index(team)]<cost: raise ValueError('Недостатньо кредитів')
    if any(dist(o,{'x':x,'y':y})<100 for o in r['bases']+r['hangars'] if o['hp']>0) or any(dist(o,{'x':x,'y':y})<100 for o in r['points']): raise ValueError('Місце зайнято')
    r['credits'][TEAMS.index(team)]-=cost
    r['ruins']=[v for v in r.get('ruins',[]) if dist(v,{'x':x,'y':y})>=60]
    if kind=='base':
        b.update(x=x,y=y,hp=b['max'],angle=angle,build_remaining=25.0,build_total=25.0,construction_id='base:'+team,build_active=False,rally=[]); target=b
    else:
        target=dict(team=team,x=x,y=y,hp=400,max=400,angle=angle,build_remaining=15.0,build_total=15.0,construction_id='hangar:'+secrets.token_hex(8),build_active=False); r['hangars'].append(target)
    assign_builder(r,team,builder_id,target['construction_id'])

def assign_builder(r,team,builder_id,target_id):
    if not isinstance(builder_id,str) or not isinstance(target_id,str): raise ValueError('Некоректний запит')
    u=next((u for u in r['units'] if u['id']==builder_id and u['team']==team and u['type']=='medic' and u['variant']==5 and u['hp']>0),None)
    target=next((b for b in r['bases']+r['hangars'] if b.get('construction_id')==target_id and b['team']==team and b['hp']>0 and b.get('build_remaining',0)>0),None)
    if not u or not target: raise ValueError('Оберіть свій дрон 05 та незавершену будівлю')
    u['clear_target']=None;u['build_target']=target_id; u['order']=None; u['guard']=None; u['waypoints']=[]; u['rally_active']=False

def construction_target(r,u):
    return next((b for b in r['bases']+r['hangars'] if b.get('construction_id')==u.get('build_target') and u.get('build_target') and b['team']==u['team'] and b['hp']>0 and b.get('build_remaining',0)>0),None)

def fly_construction(u,target,dt):
    dx=u['x']-target['x']; dy=u['y']-target['y']; d=math.hypot(dx,dy); a=math.atan2(dy,dx) if d>0.001 else 0.0
    if abs(d-55)>5:
        x=target['x']+math.cos(a)*55; y=target['y']+math.sin(a)*55
    else:
        a+=min(1.0,u['speed']/55)*dt; x=target['x']+math.cos(a)*55; y=target['y']+math.sin(a)*55
    dx=x-u['x'];dy=y-u['y'];length=math.hypot(dx,dy)
    if length>0:
        step=min(length,u['speed']*dt);u['x']+=dx/length*step;u['y']+=dy/length*step;u['fuel']=max(0,u['fuel']-step*.25);u['moving']=step>0;u['facing']=math.atan2(dy,dx)

def advance_construction(r,dt):
    for b in r['bases']+r['hangars']:
        if b['hp']<=0 or b.get('build_remaining',0)<=0:
            b['build_active']=False; continue
        active=any(u.get('build_target')==b.get('construction_id') and b.get('construction_id') and u['team']==b['team'] and u['hp']>0 and u['fuel']>0 and 45<=dist(u,b)<=65 for u in r['units'])
        b['build_active']=bool(active)
        if active: b['build_remaining']=max(0,b['build_remaining']-dt)

def update_points(r, dt):
    """Capture requires 60 seconds with an uncontested drone in range.

    A contest pauses progress while the capturing side remains; leaving the
    area resets progress. The existing owner keeps income/vision until lost.
    """
    for p in r['points']:
        p.setdefault('hp', 300); p.setdefault('max', 300); p.setdefault('level', 1)
        p.setdefault('capture_team', None)
        p.setdefault('capture_time', 0.0)
        p.setdefault('payout_time', 0.0)
        nearby = {u['team'] for u in r['units'] if u['hp'] > 0 and dist(u, p) < 55}
        contested = any(not allied(r, a, b) for a in nearby for b in nearby)
        p['capture_paused'] = bool(contested and p['capture_team'] in nearby)
        captured = False
        if not nearby:
            p['capture_team'] = None; p['capture_time'] = 0.0
        elif contested:
            if p['capture_team'] not in nearby:
                p['capture_team'] = None; p['capture_time'] = 0.0
        elif p['owner'] and any(allied(r, t, p['owner']) for t in nearby):
            p['capture_team'] = None; p['capture_time'] = 0.0
        else:
            team = p['capture_team'] if p['capture_team'] in nearby else next(t for t in TEAMS if t in nearby)
            if p['capture_team'] != team:
                p['capture_team'] = team; p['capture_time'] = 0.0
            p['capture_time'] += dt
            if p['capture_time'] >= 60 - 1e-8:
                p['owner'] = team; p['rally']=[]; p['capture_team'] = None; p['capture_time'] = 0.0
                p['payout_time'] = 0.0; captured = True
        if p['owner'] and p['hp'] > 0 and not captured:
            p['payout_time'] += dt
            while p['payout_time'] >= 10 - 1e-8:
                p['payout_time'] = max(0, p['payout_time'] - 10)
                r['credits'][TEAMS.index(p['owner'])] += 25 * p['level']
        elif not p['owner'] or p['hp'] <= 0:
            p['payout_time'] = 0.0

def manage_point(r, team, point_index, action):
    if type(point_index) is not int or not 0 <= point_index < len(r['points']): raise ValueError('Некоректний об’єкт')
    p=r['points'][point_index]; index=TEAMS.index(team)
    if p['owner'] != team: raise ValueError('Можна керувати лише власним об’єктом')
    p.setdefault('hp',300); p.setdefault('max',300); p.setdefault('level',1)
    if action=='point_upgrade':
        cost=(200,250,300)[point_index%3]*p['level']
        if p['hp']<=0: raise ValueError('Спочатку відремонтуйте об’єкт')
        if p['level']>=3 or r['credits'][index]<cost: raise ValueError('Максимальний рівень або недостатньо кредитів')
        r['credits'][index]-=cost; p['level']+=1
    elif action=='point_repair':
        if p['hp']>=p['max'] or r['credits'][index]<100: raise ValueError('Об’єкт цілий або недостатньо кредитів')
        r['credits'][index]-=100; p['hp']=min(p['max'],max(0,p['hp'])+150)
    elif action=='point_fortify':
        count=sum(t.get('point_index')==point_index and t['team']==team for t in r['turrets'])
        if p['hp']<=0: raise ValueError('Спочатку відремонтуйте об’єкт')
        if count>=2 or r['credits'][index]<200: raise ValueError('Ліміт захисту або недостатньо кредитів')
        r['credits'][index]-=200
        r['turrets'].append(dict(team=team,x=max(30,min(1070,p['x']+(-60 if count==0 else 60))),y=max(30,min(620,p['y']+52)),hp=220,max=220,cool=0,route_id=secrets.token_hex(8),point_index=point_index))
    else: raise ValueError('Некоректна дія')

def plan_ai(r):
    """Third faction in co-op uses normal credits and prioritizes capture."""
    team = 'third'; own = [u for u in r['units'] if u['team'] == team and u['hp'] > 0 and not construction_target(r,u)]
    for i,p in enumerate(r['points']):
        if p['owner']==team and p.get('hp',300)<150 and r['credits'][2]>=100:
            manage_point(r,team,i,'point_repair'); break
    targets = [p for p in r['points'] if p['owner'] != team]
    assigned = set(); used = set()
    # Keep whoever is already capturing in place.
    for i,p in enumerate(targets):
        present = next((u for u in own if u['id'] not in used and dist(u,p)<50), None)
        if present:
            present['order']={'x':p['x'],'y':p['y']}; present['guard']=None
            assigned.add(i); used.add(present['id'])
    for i,p in enumerate(targets):
        candidates=[u for u in own if u['id'] not in used]
        if i not in assigned and candidates:
            u=min(candidates,key=lambda v:dist(v,p));u['order']={'x':p['x'],'y':p['y']};u['guard']=None;used.add(u['id'])
    attack = r['elapsed'] > 90 and len(own) >= 4 and int(r['elapsed']//35)%2 == 1
    r['ai_tactic'] = 'attack' if attack else ('capture' if targets else 'defend')
    enemies=[b for b in r['bases'][:2] if b['hp']>0]
    for u in own:
        if u['id'] in used: continue
        if attack and enemies:
            b=min(enemies,key=lambda v:dist(u,v));u['order']={'x':b['x'],'y':b['y']};u['guard']=None
        else:
            controlled=[p for p in r['points'] if p['owner']==team]
            p=min(controlled,key=lambda v:dist(u,v)) if controlled else r['bases'][2]
            u['guard']={'x':p['x'],'y':p['y'],'radius':u['range']+65};u['order']=None


def ai_step(r):
    if r['mode']!='coop': return
    base=r['bases'][2]; builder=next((u for u in r['units'] if u['team']=='third' and u['type']=='medic' and u['variant']==5 and u['hp']>0),None)
    if base['hp']<=0:
        if builder and r['credits'][2]>=500:
            try: place_structure(r,'third',builder['id'],'base',max(60,min(world_size(r)[0]-60,builder['x'])),max(60,min(world_size(r)[1]-60,builder['y'])),0)
            except ValueError: pass
        return
    if base.get('build_remaining',0)>0: return
    if not any(h['team']=='third' and h['hp']>0 for h in r['hangars']):
        if not builder and r['credits'][2]>=240:
            try: launch_builder(r,'third'); builder=r['units'][-1]
            except ValueError: pass
        if builder and r['credits'][2]>=300:
            try: place_structure(r,'third',builder['id'],'hangar',max(60,min(world_size(r)[0]-60,base['x']+120)),max(60,min(world_size(r)[1]-60,base['y']+40)),0)
            except ValueError: pass
    if r['elapsed']>=r['ai_next_plan']:
        plan_ai(r); r['ai_next_plan']=r['elapsed']+6
    if r['elapsed']>=r['ai_next_spawn']:
        own=[u for u in r['units'] if u['team']=='third']
        affordable=[kind for kind in ('scout','recon','heavy','bomber','medic') if COSTS[kind]<=r['credits'][2]]
        if len(own)<20 and affordable and any(h['team']=='third' and h['hp']>0 and h.get('build_remaining',0)<=0 for h in r['hangars']):
            # Alternating economy and combat choices produces small and large pushes.
            preferred=('recon','scout','heavy','scout','bomber','medic')[int(r['elapsed']//10)%6]
            kind=preferred if preferred in affordable else affordable[0]
            r['credits'][2]-=COSTS[kind]; h=next(h for h in r['hangars'] if h['team']=='third' and h['hp']>0 and h.get('build_remaining',0)<=0); gate_event(r,h); r['units'].append(unit('third',kind,max(20,min(world_size(r)[0]-20,h['x']+20)),max(20,min(world_size(r)[1]-20,h['y']+35))))
            r['ai_next_plan']=r['elapsed']
        r['ai_next_spawn']=r['elapsed']+8+secrets.randbelow(9)

def tick(r):
    now=time.monotonic(); dt=min(now-r['last'], .2); r['last']=now
    if not all(r['tokens']) or r['winner']: return
    r['elapsed']+=dt; r['income']+=dt
    r['events']=[e for e in r['events'] if r['elapsed']-e['time']<2]
    update_points(r, dt)
    while r['income']>=5:
        r['income']-=5
        for i in range(len(TEAMS)):
            if r['bases'][i]['hp']>0 and r['bases'][i].get('build_remaining',0)<=0: r['credits'][i]+=25
    ai_step(r)
    for u in r['units']:
        if u['hp']<=0: continue
        u['cool']-=dt; u['moving']=False
        home=next(b for b in r['bases'] if b['team']==u['team'])
        if home['hp']>0 and home.get('build_remaining',0)<=0 and dist(u,home)<90: u['fuel']=min(u['max_fuel'],u['fuel']+180*dt)
        if u['fuel']<=0 and not (u['type']!='medic' and retaliation_target(r,u) and dist(u,retaliation_target(r,u))<u['range']):
            u['order']=None; u['build_target']=None; u['clear_target']=None; u['waypoints']=[]
            if home['hp']<=0 or home.get('build_remaining',0)>0: continue
            d=dist(u,home)
            if d>65:
                step=min(d-65,u['speed']*dt); u['moving']=step>0; u['facing']=math.atan2(home['y']-u['y'],home['x']-u['x']); u['x']+=(home['x']-u['x'])/d*step; u['y']+=(home['y']-u['y'])/d*step
            else: u['fuel']=min(u['max_fuel'],u['fuel']+180*dt)
            continue
        target=construction_target(r,u)
        if target:
            fly_construction(u,target,dt); continue
        elif u.get('build_target'): u['build_target']=None
        if u.get('clear_target') and clean_step(r,u,dt): continue
        guard=u.get('guard'); guard_target=None
        if guard:
            threats=[v for v in r['units'] if v['hp']>0 and not allied(r,u['team'],v['team']) and dist(v,guard)<=guard['radius']]
            if threats: guard_target=min(threats,key=lambda v:dist(u,v))
        if u['type']=='medic':
            damaged=[v for v in r['units']+r['bases']+r['turrets']+r['hangars'] if v is not u and allied(r,u['team'],v['team']) and 0<v['hp']<v['max'] and dist(u,v)<u['range']] + [p for p in r['points'] if p['owner'] and allied(r,u['team'],p['owner']) and p['hp']<p['max'] and dist(u,p)<u['range']]
            if damaged and u['cool']<=0:
                target=min(damaged,key=lambda v:v['hp']/v['max']); target['hp']=min(target['max'],max(0,target['hp'])+u['heal']); u['cool']=1
        else:
            opponents=[v for v in r['units']+r['bases']+r['turrets']+r['hangars'] if not allied(r,u['team'],v['team']) and v['hp']>0] + [p for p in r['points'] if p['owner'] and not allied(r,u['team'],p['owner']) and p['hp']>0]
            retaliation=retaliation_target(r,u)
            target=retaliation or (guard_target if guard else (min(opponents,key=lambda v:dist(u,v)) if opponents else None))
            if target and dist(u,target)<u['range']+(35 if target['max']==1000 else 0):
                if u['cool']<=0:
                    r['event_seq']+=1; r['events'].append(dict(id=r['event_seq'], time=r['elapsed'], x=u['x'], y=u['y'], tx=target['x'], ty=target['y'], kind=u['type'], variant=u['variant'], team=u['team']))
                    damage=u['damage']*(1+(r['levels'][TEAMS.index(u['team'])]-1)*.25)
                    if u['type']=='scout' and target in r['units']: damage*=1.2
                    hit(target,damage); mark_retaliation(r,target,u); record_resource_hit(r,target); record_hangar_hit(r,target)
                    if u['type']=='bomber':
                        for other in opponents:
                            if other is not target and dist(other,target)<45: hit(other,damage*.4); mark_retaliation(r,other,u); record_resource_hit(r,other); record_hangar_hit(r,other)
                    u['cool']=1.6 if u['type']=='bomber' else (1.1 if u['type']=='heavy' else .65)
                continue
        dest=(retaliation_target(r,u) if u['type']!='medic' else None) or ((guard_target if guard_target and u['type']!='medic' else guard) if guard else u['order'])
        if dest:
            dx=dest['x']-u['x']; dy=dest['y']-u['y']; length=math.hypot(dx,dy)
            if length>6:
                step=min(length,u['speed']*dt); u['moving']=step>0; u['facing']=math.atan2(dy,dx); u['x']+=dx/length*step; u['y']+=dy/length*step; u['fuel']=max(1 if u.get('rally_active') or u.get('retaliation') or u.get('defense_return') else 0,u['fuel']-step)
            elif u['order']: advance_order(u)
    advance_construction(r,dt)
    for t in r['turrets']:
        t['cool']-=dt
        enemies=[u for u in r['units'] if not allied(r,t['team'],u['team']) and u['hp']>0 and dist(t,u)<155]
        if enemies and t['cool']<=0:
            target=min(enemies,key=lambda u:dist(t,u)); hit(target,18); mark_retaliation(r,target,t); t['cool']=1
            r['event_seq']+=1; r['events'].append(dict(id=r['event_seq'],time=r['elapsed'],x=t['x'],y=t['y'],tx=target['x'],ty=target['y'],kind='turret',team=t['team']))
    destroyed={b['team'] for b in r['bases'] if b['hp']<=0 and not any(u['team']==b['team'] and u['hp']>0 for u in r['units'])}
    for h in r['hangars']:
        if h['hp']<=0:
            r.setdefault('ruins',[]).append(dict(id=secrets.token_hex(8),x=h['x'],y=h['y'],angle=h.get('angle',0),team=h['team'])); r['ruins']=r['ruins'][-50:]
            r['event_seq']+=1; r['events'].append(dict(id=r['event_seq'],time=r['elapsed'],x=h['x'],y=h['y'],tx=h['x'],ty=h['y'],kind='explosion',team=h['team'],subtype='heavy'))
    for u in r['units']:
        if u.get('build_target') and not construction_target(r,u): u['build_target']=None
        if u['hp']<=0 or u['team'] in destroyed:
            r['event_seq']+=1; r['events'].append(dict(id=r['event_seq'],time=r['elapsed'],x=u['x'],y=u['y'],tx=u['x'],ty=u['y'],kind='explosion',team=u['team'],subtype=u['type'],variant=u['variant']))
    r['units']=[u for u in r['units'] if u['hp']>0 and u['team'] not in destroyed]
    r['hangars']=[h for h in r['hangars'] if h['hp']>0 and h['team'] not in destroyed]
    r['turrets']=[t for t in r['turrets'] if t['hp']>0 and t['team'] not in destroyed and ('point_index' not in t or r['points'][t['point_index']]['owner']==t['team'])]
    for p in r['points']:
        if p['owner'] in destroyed: p['owner']=None; p['rally']=[]; p['payout_time']=0.0
    alive=[b['team'] for b in r['bases'] if b['hp']>0 or any(u['team']==b['team'] and u['hp']>0 for u in r['units'])]
    if r['mode']=='ffa':
        if len(alive)==1: r['winner']=alive[0]
    elif not any(t in alive for t in TEAMS[:2]): r['winner']='third'
    elif 'third' not in alive: r['winner']='alliance'

def worker():
    while True:
        time.sleep(.05)
        with lock:
            for code,r in list(rooms.items()):
                if time.monotonic()-r['touched']>3600: del rooms[code]
                else: tick(r)

class Handler(SimpleHTTPRequestHandler):
    def __init__(self,*args,**kwargs): super().__init__(*args,directory=str(ROOT),**kwargs)
    def response(self,data,status=200):
        raw=json.dumps(data).encode(); self.send_response(status); self.send_header('Content-Type','application/json'); self.send_header('Cache-Control','no-store'); self.send_header('Content-Length',str(len(raw))); self.end_headers(); self.wfile.write(raw)
    def do_POST(self):
        if not self.path.startswith('/api/'): return self.response({'error':'Невідомий запит'},404)
        try:
            n=int(self.headers.get('Content-Length','0'))
            if n>16384: return self.response({'error':'Завеликий запит'},413)
            data=json.loads(self.rfile.read(n) or b'{}')
            if not isinstance(data,dict): raise ValueError()
            with lock:
                if self.path=='/api/create':
                    code=secrets.token_hex(3).upper()
                    while code in rooms: code=secrets.token_hex(3).upper()
                    mode=data.get('mode','ffa')
                    if mode not in ('ffa','team','coop'): raise ValueError()
                    map_id=data.get('map','valley'); weather='clear'
                    if not isinstance(map_id,str) or map_id not in MAPS or not isinstance(weather,str) or weather not in WEATHER: raise ValueError()
                    r=rooms[code]=new_room(mode,map_id,weather); return self.response({'code':code,'token':r['tokens'][0],'team':'ally','mode':mode,'map':map_id,'weather':weather})
                code=str(data.get('code','')).upper(); r=rooms.get(code)
                if not r: return self.response({'error':'Кімнату не знайдено'},404)
                if self.path=='/api/join':
                    if all(r['tokens']): return self.response({'error':'У кімнаті вже три гравці'},409)
                    index=r['tokens'].index(None); r['tokens'][index]=secrets.token_urlsafe(24); r['last']=time.monotonic(); r['touched']=r['last']
                    return self.response({'code':code,'token':r['tokens'][index],'team':['ally','enemy','third'][index],'mode':r['mode'],'map':r['map_id'],'weather':r['weather']})
                token=data.get('token')
                if not isinstance(token,str) or token=='AI' or token not in r['tokens']: return self.response({'error':'Немає доступу до кімнати'},403)
                index=r['tokens'].index(token); team=['ally','enemy','third'][index]; r['touched']=time.monotonic()
                if self.path=='/api/state':
                    return self.response({'units':r['units'],'bases':r['bases'],'points':r['points'],'turrets':r['turrets'],'hangars':r['hangars'],'ruins':r.get('ruins',[]),'mode':r['mode'],'map':r['map_id'],'weather':r['weather'],'events':r['events'],'credits':r['credits'][index],'level':r['levels'][index], 'elapsed':r['elapsed'],'ready':all(r['tokens']),'players':sum(bool(t) and t!='AI' for t in r['tokens']),'winner':r['winner']})
                if self.path!='/api/command': return self.response({'error':'Невідомий запит'},404)
                if not all(r['tokens']) or r['winner'] or (r['bases'][index]['hp']<=0 and not any(u['team']==team and u['hp']>0 for u in r['units'])): return self.response({'error':'Бій не активний або базу знищено'},409)
                action=data.get('action'); own=[u for u in r['units'] if u['team']==team]
                if action=='move':
                    ids=data.get('ids',[]); x=float(data['x']); y=float(data['y'])
                    if not isinstance(ids,list) or len(ids)>20 or not math.isfinite(x) or not math.isfinite(y): raise ValueError()
                    for i,u in enumerate(v for v in own if v['id'] in ids):
                        u['build_target']=None; u['clear_target']=None; u['waypoints']=[]; u['rally_active']=False; u['retaliation']=None; u['defense_return']=False; u['facing']=math.atan2(y-u['y'],x-u['x']); u['guard']=None; u['order']={'x':max(20,min(world_size(r)[0]-20,x+(i%4-1.5)*28)),'y':max(20,min(world_size(r)[1]-20,y+(i//4)*28))}
                elif action=='guard':
                    ids=data.get('ids',[]); x=float(data['x']); y=float(data['y'])
                    if not isinstance(ids,list) or len(ids)>20 or not math.isfinite(x) or not math.isfinite(y): raise ValueError()
                    x=max(20,min(world_size(r)[0]-20,x)); y=max(20,min(world_size(r)[1]-20,y))
                    for u in own:
                        if u['id'] in ids: u['build_target']=None; u['clear_target']=None; u['waypoints']=[]; u['rally_active']=False; u['retaliation']=None; u['defense_return']=False; u['guard']={'x':x,'y':y,'radius':u['range']+65}; u['order']=None
                elif action=='set_rally':
                    try: set_rally(r,team,data.get('kind'),data.get('building_id'),data.get('points'))
                    except ValueError as e: return self.response({'error':str(e)},400)
                elif action=='straighten_hangar':
                    if not isinstance(data.get('hangar_id'),str): raise ValueError('Некоректний ангар')
                    hangar=next((h for h in r['hangars'] if h.get('construction_id')==data.get('hangar_id') and h['team']==team and h['hp']>0 and h.get('build_remaining',0)<=0),None)
                    if not hangar: raise ValueError('Потрібен власний добудований ангар')
                    hangar['angle']=0
                elif action=='upgrade_hangar':
                    try: hangar_upgrade(r,team,data.get('hangar_id'))
                    except ValueError as e: return self.response({'error':str(e)},400)
                elif action=='clean_ruin':
                    try: assign_cleanup(r,team,data.get('drone_id'),data.get('ruin_id'))
                    except ValueError as e: return self.response({'error':str(e)},400)
                elif action=='build_05':
                    try: launch_builder(r,team)
                    except ValueError as e: return self.response({'error':str(e)},400)
                elif action=='place_structure':
                    try: place_structure(r,team,data.get('builder_id'),data.get('kind'),data.get('x'),data.get('y'),data.get('angle'))
                    except ValueError as e: return self.response({'error':str(e)},400)
                elif action=='resume_build':
                    try: assign_builder(r,team,data.get('builder_id'),data.get('target_id'))
                    except ValueError as e: return self.response({'error':str(e)},400)
                elif action=='build':
                    kind=data.get('kind'); variant=data.get('variant',1)
                    if kind not in COSTS or type(variant) is not int or not 1<=variant<=AVAILABLE[kind]: raise ValueError()
                    cost=COSTS[kind]+15*(variant-1)
                    hangar_id=data.get('hangar_id'); hangar=next((h for h in r['hangars'] if h['team']==team and h['hp']>0 and h.get('build_remaining',0)<=0 and (hangar_id is None or h.get('construction_id')==hangar_id)),None)
                    if not hangar: return self.response({'error':'Спочатку побудуйте ангар'},400)
                    if r['credits'][index]<cost or len(own)>=20: return self.response({'error':'Недостатньо кредитів або досягнуто ліміту'},400)
                    r['credits'][index]-=cost; base=hangar; dx,dy=(20,20); x=max(20,min(world_size(r)[0]-60,base['x']+dx)); y=max(20,min(world_size(r)[1]-60,base['y']+dy)); new=unit(team,kind,x+secrets.randbelow(40),y+secrets.randbelow(40),variant); apply_rally(new,hangar); gate_event(r,hangar); r['units'].append(new)
                elif action in ('point_upgrade','point_repair','point_fortify'):
                    try: manage_point(r,team,data.get('point_index'),action)
                    except ValueError as e: return self.response({'error':str(e)},400)
                elif action=='unit_upgrade':
                    uid=data.get('id'); target=next((u for u in own if u['id']==uid),None)
                    if target is None: return self.response({'error':'Оберіть власний дрон'},400)
                    if target['upgrading']>=3 or r['credits'][index]<120: return self.response({'error':'Недостатньо кредитів або максимальний рівень'},400)
                    r['credits'][index]-=120; target['upgrading']+=1; target['max']+=30; target['hp']+=30
                    target['armor']=min(45,target['armor']+3); target['speed']+=3
                    if target['type']=='medic': target['heal']+=4
                    else: target['damage']+=4
                elif action=='turret':
                    b=r['bases'][index]
                    if b['hp']<=0 or b.get('build_remaining',0)>0: return self.response({'error':'Дочекайтесь завершення будівництва бази'},400)
                    if r['credits'][index]<200 or sum(t['team']==team and 'point_index' not in t for t in r['turrets'])>=3: return self.response({'error':'Недостатньо кредитів або ліміт турелей'},400)
                    n=sum(t['team']==team and 'point_index' not in t for t in r['turrets']); r['credits'][index]-=200
                    r['turrets'].append(dict(team=team,x=max(30,min(1070,b['x']+70+n*25)),y=max(30,min(620,b['y']-65+n*55)),hp=220,max=220,cool=0,route_id=secrets.token_hex(8)))
                elif action=='upgrade':
                    cost=250*r['levels'][index]
                    if r['levels'][index]>=4 or r['credits'][index]<cost: return self.response({'error':'Недостатньо кредитів або досягнуто максимуму'},400)
                    r['credits'][index]-=cost; r['levels'][index]+=1
                elif action=='repair':
                    b=r['bases'][index]
                    if b['hp']<=0 or b['hp']>=b['max'] or r['credits'][index]<150: return self.response({'error':'База ціла або недостатньо кредитів'},400)
                    r['credits'][index]-=150; b['hp']=min(b['max'],b['hp']+300)
                else: raise ValueError()
                return self.response({'ok':True})
        except (ValueError,TypeError,KeyError, json.JSONDecodeError): return self.response({'error':'Некоректний запит'},400)

if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(); parser.add_argument('--port',type=int,default=8000); args=parser.parse_args()
    threading.Thread(target=worker,daemon=True).start()
    print(f'Drone Command: http://0.0.0.0:{args.port}',flush=True)
    ThreadingHTTPServer(('0.0.0.0',args.port),Handler).serve_forever()
