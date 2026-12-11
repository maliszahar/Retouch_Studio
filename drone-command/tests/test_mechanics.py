import importlib.util
import pathlib
import time
import unittest
import json
import threading
import urllib.request
import urllib.error

spec = importlib.util.spec_from_file_location('server', pathlib.Path(__file__).parents[1] / 'server.py')
game = importlib.util.module_from_spec(spec)
spec.loader.exec_module(game)

class MechanicsTest(unittest.TestCase):
    def test_maps_and_weather_use_consistent_start_positions(self):
        for name, definition in game.MAPS.items():
            room = game.new_room('coop',name,'clear')
            self.assertEqual(room['map_id'],name)
            self.assertEqual(room['weather'],'clear')
            self.assertEqual([(b['x'],b['y']) for b in room['bases']],definition['bases'])
            self.assertEqual([(p['x'],p['y']) for p in room['points']],definition['points'])
            for u in room['units']:
                self.assertTrue(0 < u['x'] < game.world_size(room)[0] and 0 < u['y'] < game.world_size(room)[1])
        with self.assertRaises(ValueError): game.new_room('ffa','unknown','clear')
        with self.assertRaises(ValueError): game.new_room('ffa','valley','unknown')

    def test_donetsk_start_positions_follow_geographic_contour(self):
        outline = json.loads((pathlib.Path(__file__).parents[1] / 'assets/donetsk-play-boundary.json').read_text())
        def contains(x, y):
            inside = False
            for (ax, ay), (bx, by) in zip(outline, outline[1:] + outline[:1]):
                if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / (by - ay) + ax:
                    inside = not inside
            return inside
        definition = game.MAPS['donetsk']
        self.assertTrue(all(contains(x, y) for x, y in definition['bases'] + definition['points']))
        self.assertFalse(contains(30, 30))

    def test_donetsk_room_supports_large_map_orders(self):
        r=game.new_room('coop','donetsk')
        self.assertEqual(game.world_size(r),(2200,1300))
        game.set_rally(r,'ally','base','ally',[{'x':2000,'y':1200}])
        self.assertEqual(r['bases'][0]['rally'][0],{'x':2000,'y':1200})
        with self.assertRaises(ValueError):
            game.set_rally(r,'ally','base','ally',[{'x':2201,'y':1200}])
        r['credits'][0]=1000
        builder=game.unit('ally','medic',1800,1000,5); r['units'].append(builder)
        game.place_structure(r,'ally',builder['id'],'hangar',1800,1000,0)
        self.assertEqual(r['hangars'][-1]['x'],1800)

    def test_builder_can_travel_to_remote_site(self):
        r=game.new_room('ffa','donetsk'); r['credits'][0]=1000
        builder=game.unit('ally','medic',900,900,5); r['units'].append(builder)
        game.place_structure(r,'ally',builder['id'],'hangar',1200,900,0)
        self.assertEqual((r['hangars'][-1]['x'],r['hangars'][-1]['y']),(1200,900))
        self.assertEqual(builder['build_target'],r['hangars'][-1]['construction_id'])
        game.advance_construction(r,1)
        self.assertEqual(r['hangars'][-1]['build_remaining'],15)

    def test_resource_upgrade_repair_and_ownership(self):
        r=game.new_room('ffa'); p=r['points'][0]; p['owner']='ally'; r['units']=[]; r['credits'][0]=1000
        game.manage_point(r,'ally',0,'point_upgrade'); self.assertEqual(p['level'],2); self.assertEqual(r['credits'][0],800)
        game.update_points(r,10); self.assertEqual(r['credits'][0],850)
        p['hp']=0; game.update_points(r,10); self.assertEqual(r['credits'][0],850)
        with self.assertRaises(ValueError): game.manage_point(r,'ally',0,'point_upgrade')
        with self.assertRaises(ValueError): game.manage_point(r,'enemy',0,'point_repair')
        with self.assertRaises(ValueError): game.manage_point(r,'ally',True,'point_repair')
        game.manage_point(r,'ally',0,'point_repair'); self.assertEqual(p['hp'],150); self.assertEqual(r['credits'][0],750)
        game.manage_point(r,'ally',0,'point_upgrade'); self.assertEqual(p['level'],3)
        with self.assertRaises(ValueError): game.manage_point(r,'ally',0,'point_upgrade')
        p['owner']='enemy'; self.assertEqual(p['level'],3)

    def test_resource_combat_and_friendly_safety(self):
        r=game.new_room('coop'); r['tokens'][1]='human'; p=r['points'][0]; p['owner']='ally'
        friendly=game.unit('enemy','scout',p['x']+20,p['y']); enemy=game.unit('third','scout',p['x']+20,p['y'])
        friendly['cool']=0; enemy['cool']=0; r['units']=[friendly]; r['last']=time.monotonic()-.05; game.tick(r)
        self.assertEqual(p['hp'],300)
        r['units']=[enemy]; r['last']=time.monotonic()-.05; game.tick(r); self.assertLess(p['hp'],300)
        self.assertTrue(any(e['kind']=='resource_hit' and e['point_index']==0 and e['owner']=='ally' for e in r['events']))

    def test_resource_commands_over_http(self):
        r=game.new_room('coop'); r['tokens'][1]='human'; r['points'][0]['owner']='ally'; r['credits'][0]=1000
        game.rooms['TEST00']=r
        server=game.ThreadingHTTPServer(('127.0.0.1',0),game.Handler)
        thread=threading.Thread(target=server.serve_forever,daemon=True); thread.start()
        def post(action,index,token):
            payload=json.dumps({'code':'TEST00','token':token,'action':action,'point_index':index}).encode()
            req=urllib.request.Request('http://127.0.0.1:%d/api/command'%server.server_port,payload,{'Content-Type':'application/json'})
            try:
                with urllib.request.urlopen(req) as response: return response.status
            except urllib.error.HTTPError as e: return e.code
        try:
            self.assertEqual(post('point_upgrade',0,'human'),400)
            self.assertEqual(post('point_upgrade',True,r['tokens'][0]),400)
            self.assertEqual(post('point_upgrade',0,r['tokens'][0]),200)
            self.assertEqual(r['points'][0]['level'],2)
            r['points'][0]['hp']=10
            self.assertEqual(post('point_repair',0,r['tokens'][0]),200)
            self.assertEqual(r['points'][0]['hp'],160)
            self.assertEqual(post('point_fortify',0,'human'),400)
            self.assertEqual(post('point_fortify',0,r['tokens'][0]),200)
            self.assertEqual(len(r['turrets']),1)
        finally:
            server.shutdown(); server.server_close(); thread.join(); del game.rooms['TEST00']

    def test_resource_costs_defenses_and_medic(self):
        r=game.new_room('coop'); r['tokens'][1]='human'; r['credits'][0]=2000
        for p in r['points']: p['owner']='ally'
        game.manage_point(r,'ally',1,'point_upgrade'); self.assertEqual(r['credits'][0],1750)
        game.manage_point(r,'ally',2,'point_upgrade'); self.assertEqual(r['credits'][0],1450)
        game.manage_point(r,'ally',0,'point_fortify'); game.manage_point(r,'ally',0,'point_fortify')
        self.assertEqual(len(r['turrets']),2); self.assertEqual(r['credits'][0],1050)
        with self.assertRaises(ValueError): game.manage_point(r,'ally',0,'point_fortify')
        with self.assertRaises(ValueError): game.manage_point(r,'enemy',0,'point_fortify')
        p=r['points'][0]; p['hp']=0; medic=game.unit('enemy','medic',p['x']+40,p['y']); medic['cool']=0
        r['units']=[medic]; r['last']=time.monotonic()-.05; game.tick(r); self.assertGreater(p['hp'],0)
        p['owner']='third'; r['units']=[]; r['last']=time.monotonic()-.05; game.tick(r); self.assertEqual(len(r['turrets']),0)

    def test_three_player_lan_construction_and_rebuild(self):
        r=game.new_room('ffa'); r['tokens'][1:]=['second','third']; game.rooms['BUILD1']=r
        server=game.ThreadingHTTPServer(('127.0.0.1',0),game.Handler); thread=threading.Thread(target=server.serve_forever,daemon=True); thread.start()
        def post(token,action,**extra):
            payload=json.dumps(dict(code='BUILD1',token=token,action=action,**extra)).encode()
            req=urllib.request.Request('http://127.0.0.1:%d/api/command'%server.server_port,payload,{'Content-Type':'application/json'})
            try:
                with urllib.request.urlopen(req) as response: return response.status
            except urllib.error.HTTPError as e: return e.code
        try:
            self.assertEqual([sum(u['team']==t for u in r['units']) for t in game.TEAMS],[2,2,2])
            first=r['tokens'][0]; r['credits'][0]=2000
            for ix,(token,x,y) in enumerate([('second',840,210),('third',630,170)],start=1):
                r['credits'][ix]=2000; self.assertEqual(post(token,'build_05'),200); worker=r['units'][-1]
                self.assertEqual(post(token,'place_structure',builder_id=worker['id'],kind='hangar',x=x,y=y,angle=270),200)
                self.assertEqual(r['hangars'][-1]['team'],game.TEAMS[ix])
            self.assertEqual(post(first,'build',kind='scout',variant=1),400,'no hangar initially')
            self.assertEqual(post(first,'build_05'),200); builder=r['units'][-1]
            self.assertEqual((builder['team'],builder['type'],builder['variant']),('ally','medic',5))
            place=dict(builder_id=builder['id'],kind='hangar',x=260,y=560,angle=90)
            self.assertEqual(post('second','place_structure',**place),400,'cannot use another player builder')
            self.assertEqual(post(first,'place_structure',**place),200); h=r['hangars'][-1]
            self.assertEqual((h['angle'],h['build_remaining']),(90,15))
            self.assertEqual(post(first,'build',kind='scout',variant=1),400,'must finish construction')
            self.assertEqual(post(first,'set_rally',kind='hangar',building_id=h['construction_id'],points=[{'x':300,'y':500}]),400,'unfinished hangar has no rally')
            game.advance_construction(r,14);self.assertGreater(h['build_remaining'],0)
            self.assertEqual(post(first,'move',ids=[builder['id']],x=450,y=450),200); self.assertIsNone(builder.get('build_target'))
            paused=h['build_remaining'];game.advance_construction(r,2);self.assertEqual(h['build_remaining'],paused)
            self.assertEqual(post('second','resume_build',builder_id=builder['id'],target_id=h['construction_id']),400)
            self.assertEqual(post(first,'resume_build',builder_id=builder['id'],target_id=h['construction_id']),200)
            game.advance_construction(r,1);self.assertEqual(h['build_remaining'],0)
            self.assertEqual(post('second','straighten_hangar',hangar_id=h['construction_id']),400)
            self.assertEqual(h['angle'],90)
            self.assertEqual(post(first,'straighten_hangar',hangar_id=h['construction_id']),200)
            self.assertEqual(h['angle'],0)
            route=[{'x':320,'y':540},{'x':390,'y':500}]
            self.assertEqual(post('second','set_rally',kind='hangar',building_id=h['construction_id'],points=route),400)
            self.assertEqual(post(first,'set_rally',kind='hangar',building_id=h['construction_id'],points=route*6),400)
            self.assertEqual(post(first,'set_rally',kind='hangar',building_id=h['construction_id'],points=[{'x':True,'y':2}]),400)
            self.assertEqual(post(first,'set_rally',kind='hangar',building_id=h['construction_id'],points=route),200)
            self.assertEqual(post(first,'build',kind='scout',variant=1,hangar_id=h['construction_id']),200)
            scout=r['units'][-1];self.assertAlmostEqual(h['door_open_until'],r['elapsed']+1.8);self.assertEqual(scout['order'],route[0]);self.assertEqual(scout['waypoints'],route[1:])
            state_req=urllib.request.Request('http://127.0.0.1:%d/api/state'%server.server_port,json.dumps({'code':'BUILD1','token':'second'}).encode(),{'Content-Type':'application/json'})
            with urllib.request.urlopen(state_req) as response: state=json.load(response)
            self.assertEqual(next(v for v in state['hangars'] if v['construction_id']==h['construction_id'])['door_open_until'],h['door_open_until']);self.assertIn('ruins',state)
            self.assertEqual(post(first,'move',ids=[scout['id']],x=100,y=200),200);self.assertEqual(scout['waypoints'],[])
            self.assertTrue(any(e['kind']=='hangar_door' and e['team']=='ally' for e in r['events']))
            self.assertEqual(post('second','upgrade_hangar',hangar_id=h['construction_id']),400)
            self.assertEqual(post(first,'upgrade_hangar',hangar_id=h['construction_id']),200);self.assertEqual((h['level'],h['max']),(2,550))
            self.assertEqual(post(first,'upgrade_hangar',hangar_id=h['construction_id']),200);self.assertEqual((h['level'],h['max']),(3,700))
            self.assertEqual(post(first,'upgrade_hangar',hangar_id=h['construction_id']),400)
            r['ruins'].append({'id':'test-ruin','x':300,'y':540,'team':'enemy'})
            self.assertEqual(post('second','clean_ruin',drone_id=builder['id'],ruin_id='test-ruin'),400)
            self.assertEqual(post(first,'clean_ruin',drone_id=builder['id'],ruin_id='test-ruin'),200);self.assertEqual(builder['clear_target'],'test-ruin')
            self.assertEqual(post(first,'move',ids=[builder['id']],x=450,y=450),200);self.assertIsNone(builder['clear_target'])
            r['credits'][0]=3000
            self.assertEqual(post(first,'set_rally',kind='base',building_id='ally',points=route),200)
            self.assertEqual(post('second','set_rally',kind='base',building_id='ally',points=route),400)
            self.assertEqual(post(first,'build_05'),200); self.assertEqual(r['units'][-1]['order'],route[0])
            r['bases'][0]['hp']=0; r['last']=time.monotonic()-.05;game.tick(r)
            self.assertFalse(r['winner']);self.assertTrue(any(u['id']==builder['id'] for u in r['units']))
            self.assertEqual(post(first,'place_structure',builder_id=builder['id'],kind='base',x=builder['x']-90,y=builder['y']-70,angle=180),200)
            self.assertEqual(r['bases'][0]['build_remaining'],25);self.assertEqual(r['bases'][0]['angle'],180)
            self.assertEqual(post(first,'build_05'),400,'HQ cannot produce while unfinished')
            self.assertEqual(post(first,'turret'),400,'unfinished HQ cannot produce defenses')
            self.assertEqual(post(first,'set_rally',kind='base',building_id='ally',points=[]),400,'unfinished HQ has no rally')
            self.assertEqual(post(first,'place_structure',builder_id=builder['id'],kind='base',x=builder['x'],y=builder['y'],angle=0),400)
            builder['x']=r['bases'][0]['x']+55; builder['y']=r['bases'][0]['y'];game.advance_construction(r,25); self.assertEqual(r['bases'][0]['build_remaining'],0)
            self.assertEqual(post(first,'build_05'),200)
            r['bases'][0]['hp']=0;r['units']=[u for u in r['units'] if u['team']!='ally'];r['last']=time.monotonic()-.05;game.tick(r)
            self.assertEqual(post(first,'build_05'),409,'eliminated player cannot command')
        finally:
            server.shutdown();server.server_close();thread.join();del game.rooms['BUILD1']

    def test_rally_routes_validate_copy_and_follow_in_order(self):
        r=game.new_room('ffa');r['tokens'][1:]=['second','third'];r['credits'][0]=2000
        path=[{'x':220,'y':540},{'x':250,'y':540},{'x':280,'y':540}]
        game.set_rally(r,'ally','base','ally',path);game.launch_builder(r,'ally');u=r['units'][-1]
        self.assertEqual(u['order'],path[0]);self.assertEqual(u['waypoints'],path[1:])
        path[1]['x']=999;self.assertEqual(u['waypoints'][0]['x'],250)
        for expected in [250,280,None]:
            u['x']=u['order']['x'];u['y']=u['order']['y'];r['last']=time.monotonic()-.05;game.tick(r)
            self.assertEqual(u['order']['x'] if u['order'] else None,expected)
        with self.assertRaises(ValueError):game.set_rally(r,'enemy','base','ally',[])
        for bad in ([{'x':float('nan'),'y':1}],[{'x':-1,'y':0}],[{'x':0,'y':651}],[{'x':True,'y':0}],['bad'],[{'x':1,'y':1}]*11):
            with self.assertRaises(ValueError):game.set_rally(r,'ally','base','ally',bad)
        game.set_rally(r,'ally','base','ally',[]);self.assertEqual(r['bases'][0]['rally'],[])
        p=r['points'][0];p['owner']='ally';game.set_rally(r,'ally','point',0,[{'x':1,'y':2}]);self.assertEqual(p['rally'][0]['x'],1)
        with self.assertRaises(ValueError):game.set_rally(r,'enemy','point',0,[])
        r['credits'][0]=2000;game.manage_point(r,'ally',0,'point_fortify');t=r['turrets'][0]
        game.set_rally(r,'ally','turret',t['route_id'],[{'x':1,'y':2}]);self.assertEqual(len(t['rally']),1)
        with self.assertRaises(ValueError):game.set_rally(r,'enemy','turret',t['route_id'],[])

    def test_rally_reaches_last_point_with_low_fuel_and_stays(self):
        r=game.new_room('ffa');r['tokens'][1:]=['second','third']
        u=game.unit('ally','medic',300,200,1);u['speed']=1000;u['fuel']=2
        r['units']=[u]
        game.apply_rally(u,{'rally':[{'x':500,'y':200},{'x':700,'y':200}]})
        for _ in range(15):
            r['last']=time.monotonic()-.2;game.tick(r)
        self.assertAlmostEqual(u['x'],700,delta=6)
        self.assertIsNone(u['order']);self.assertFalse(u['rally_active']);self.assertEqual(u['fuel'],1)
        x,y=u['x'],u['y']
        for _ in range(10):
            r['last']=time.monotonic()-.2;game.tick(r)
        self.assertEqual((u['x'],u['y']),(x,y))

    def test_drones_retaliate_against_out_of_range_attacker_and_turret(self):
        r=game.new_room('ffa');r['tokens'][1:]=['second','third']
        defender=game.unit('ally','scout',300,300);attacker=game.unit('enemy','bomber',430,300)
        r['units']=[defender,attacker];defender['cool']=0;attacker['cool']=0;before=attacker['hp']
        for _ in range(30):
            r['last']=time.monotonic()-.1;game.tick(r)
        self.assertLess(attacker['hp'],before,'drone closes distance and returns fire')
        self.assertGreater(defender['x'],300)
        attacker['hp']=0
        for _ in range(45):
            r['last']=time.monotonic()-.1;game.tick(r)
        self.assertAlmostEqual(defender['x'],300,delta=6,msg='defender returns to its original position')
        r=game.new_room('ffa');r['tokens'][1:]=['second','third']
        defender=game.unit('ally','scout',300,300);r['units']=[defender]
        turret=dict(team='enemy',x=440,y=300,hp=220,max=220,cool=0,route_id='enemy-gun');r['turrets']=[turret]
        for _ in range(30):
            r['last']=time.monotonic()-.1;game.tick(r)
        self.assertLess(turret['hp'],220,'drone responds to attacking turret')
        medic=game.unit('ally','medic',300,300);r['units'].append(medic)
        game.mark_retaliation(r,medic,turret);self.assertNotIn('retaliation',medic,'unarmed repair drone stays unarmed')
        r['mode']='coop';friend=game.unit('enemy','scout',300,300);r['units'].append(friend)
        game.mark_retaliation(r,defender,friend);self.assertNotEqual((defender.get('retaliation') or {}).get('id'),friend['id'])

    def test_worker_orbit_pause_resume_and_authorization(self):
        r=game.new_room('ffa'); r['tokens'][1:]=['second','third']; r['credits'][0]=2000
        game.launch_builder(r,'ally'); u=r['units'][-1]; game.place_structure(r,'ally',u['id'],'hangar',300,540,37); h=r['hangars'][0]
        self.assertEqual(h['angle'],37); self.assertEqual(u['build_target'],h['construction_id'])
        game.advance_construction(r,1); self.assertEqual(h['build_remaining'],15,'approaching worker does not build remotely')
        for _ in range(60): game.fly_construction(u,h,.05); game.advance_construction(r,.05)
        self.assertLess(h['build_remaining'],15); before=h['build_remaining']
        oldx,oldy=u['x'],u['y'];game.fly_construction(u,h,.05);self.assertAlmostEqual(u['facing'],game.math.atan2(u['y']-oldy,u['x']-oldx))
        u['build_target']=None;game.advance_construction(r,5);self.assertEqual(h['build_remaining'],before)
        with self.assertRaises(ValueError): game.assign_builder(r,'enemy',u['id'],h['construction_id'])
        with self.assertRaises(ValueError): game.assign_builder(r,'ally',u['id'],'invalid')
        game.assign_builder(r,'ally',u['id'],h['construction_id']);game.advance_construction(r,1);self.assertLess(h['build_remaining'],before)
        u['hp']=0;before=h['build_remaining'];game.advance_construction(r,3);self.assertEqual(h['build_remaining'],before)

    def test_full_hq_build_does_not_exhaust_fuel(self):
        r=game.new_room('ffa');r['credits'][0]=2000;game.launch_builder(r,'ally');u=r['units'][-1]
        r['bases'][0]['hp']=0;game.place_structure(r,'ally',u['id'],'base',u['x']+120,u['y']-30,123);h=r['bases'][0]
        for _ in range(600):
            game.fly_construction(u,h,.05);game.advance_construction(r,.05)
            if h['build_remaining']<=0: break
        self.assertEqual(h['build_remaining'],0);self.assertGreater(u['fuel'],0)
        self.assertEqual(h['angle'],123)

    def test_lan_unfinished_structures_are_damageable_and_destroyed(self):
        for kind in ('hangar','base'):
            with self.subTest(kind=kind):
                r=game.new_room('ffa');r['tokens'][1:]=['second','third'];r['credits'][0]=2000
                game.launch_builder(r,'ally');builder=r['units'][-1]
                if kind=='base':r['bases'][0]['hp']=0
                game.place_structure(r,'ally',builder['id'],kind,300,540,0)
                structure=r['hangars'][0] if kind=='hangar' else r['bases'][0]
                attacker=game.unit('enemy','heavy',300,480); attacker['damage']=100
                builder['x']=355;builder['y']=540
                r['units']=[builder,attacker];r['last']=time.monotonic()-.1;game.tick(r)
                self.assertEqual(structure['hp'],structure['max']-100)
                if kind=='hangar': self.assertIn('last_hit_at',structure)
                self.assertGreater(structure['build_remaining'],0)
                # Finishing a damaged site must not restore its health.
                hp=structure['hp'];game.advance_construction(r,100)
                self.assertEqual(structure['build_remaining'],0);self.assertEqual(structure['hp'],hp)
                structure['build_remaining']=10;structure['build_active']=True;builder['build_target']=structure['construction_id']
                structure['hp']=1;attacker['cool']=0;r['last']=time.monotonic()-.1;game.tick(r)
                self.assertLessEqual(structure['hp'],0);self.assertFalse(structure['build_active']);self.assertIsNone(builder['build_target'])
                if kind=='hangar':
                    self.assertNotIn(structure,r['hangars'])
                    self.assertEqual(len(r['ruins']),1);self.assertEqual((r['ruins'][0]['x'],r['ruins'][0]['y'],r['ruins'][0]['team']),(structure['x'],structure['y'],'ally'))
                    self.assertEqual(len([e for e in r['events'] if e['kind']=='explosion' and e.get('subtype')=='heavy']),1)
                else: self.assertEqual(r['bases'][0]['hp'],structure['hp'])

    def test_friendly_fire_never_damages_unfinished_site(self):
        r=game.new_room('coop');r['tokens'][1]='second';r['credits'][0]=2000;game.launch_builder(r,'ally');u=r['units'][-1]
        game.place_structure(r,'ally',u['id'],'hangar',300,540,0);h=r['hangars'][0]
        r['units']=[u,game.unit('enemy','heavy',300,530)];r['last']=time.monotonic()-.1;game.tick(r)
        self.assertEqual(h['hp'],h['max'])

    def test_ruin_survives_ticks_and_is_cleared_by_new_construction(self):
        r=game.new_room('ffa');r['tokens'][1:]=['second','third'];r['credits'][0]=3000
        game.launch_builder(r,'ally');u=r['units'][-1];game.place_structure(r,'ally',u['id'],'hangar',300,540,42)
        r['hangars'][0]['hp']=0;r['last']=time.monotonic()-.05;game.tick(r)
        self.assertEqual(len(r['ruins']),1);self.assertEqual(r['ruins'][0]['angle'],42)
        r['last']=time.monotonic()-.05;game.tick(r);self.assertEqual(len(r['ruins']),1,'ruin created once')
        game.place_structure(r,'ally',u['id'],'hangar',300,540,0);self.assertEqual(r['ruins'],[],'new construction clears debris')

    def test_hangar_upgrades_cleanup_and_attack_alert(self):
        r=game.new_room('ffa');r['tokens'][1:]=['second','third'];r['credits'][0]=2000;game.launch_builder(r,'ally');u=r['units'][-1]
        game.place_structure(r,'ally',u['id'],'hangar',300,540,0);h=r['hangars'][0]
        with self.assertRaises(ValueError):game.hangar_upgrade(r,'ally',h['construction_id'])
        h['build_remaining']=0;h['hp']=250;before=r['credits'][0];game.hangar_upgrade(r,'ally',h['construction_id'])
        self.assertEqual((h['level'],h['hp'],h['max'],r['credits'][0]),(2,400,550,before-200))
        with self.assertRaises(ValueError):game.hangar_upgrade(r,'enemy',h['construction_id'])
        r['elapsed']=10;game.record_hangar_hit(r,h);self.assertEqual(h['last_hit_at'],10)
        h['hp']=0;r['last']=time.monotonic()-.05;game.tick(r);debris=r['ruins'][0];self.assertIn('id',debris)
        with self.assertRaises(ValueError):game.assign_cleanup(r,'enemy',u['id'],debris['id'])
        with self.assertRaises(ValueError):game.assign_cleanup(r,'ally',u['id'],'wrong')
        game.assign_cleanup(r,'ally',u['id'],debris['id']);self.assertEqual(debris['clean_left'],4)
        u['x']=debris['x']+28;u['y']=debris['y'];game.clean_step(r,u,1);self.assertEqual(debris['clean_left'],3)
        u['clear_target']=None;r['last']=time.monotonic()-.05;game.tick(r);self.assertEqual(debris['clean_left'],3,'interrupted cleanup pauses')
        game.assign_cleanup(r,'ally',u['id'],debris['id']);r['units']=[u]
        for _ in range(65):
            r['last']=time.monotonic()-.05;game.tick(r)
            if not r['ruins']: break
        self.assertEqual(r['ruins'],[]);self.assertIsNone(u['clear_target'])

    def test_variant_stats_and_armor(self):
        for kind in game.STATS:
            one = game.unit('ally', kind, 0, 0, 1)
            ten = game.unit('ally', kind, 0, 0, 10)
            self.assertGreater(ten['armor'], one['armor'])
            self.assertGreater(ten['max_fuel'], one['max_fuel'])
            self.assertNotEqual(ten['speed'], one['speed'])
        target = game.unit('ally', 'heavy', 0, 0)
        before = target['hp']
        game.hit(target, 100)
        self.assertAlmostEqual(before - target['hp'], 76)

    def test_bomber_splash_and_ally_safety(self):
        r = game.new_room('coop'); r['tokens'][1] = 'human'
        bomber = game.unit('ally', 'bomber', 400, 400)
        enemy1 = game.unit('third', 'scout', 500, 400)
        enemy2 = game.unit('third', 'scout', 505, 405)
        friend = game.unit('enemy', 'scout', 505, 395)
        enemy1['cool'] = enemy2['cool'] = friend['cool'] = 10
        r['units'] = [bomber, enemy1, enemy2, friend]
        r['last'] = time.monotonic() - .05
        game.tick(r)
        self.assertLess(enemy1['hp'], enemy1['max'])
        self.assertLess(enemy2['hp'], enemy2['max'])
        self.assertEqual(r['events'][0]['kind'], 'bomber')
        self.assertGreater(game.unit('ally','recon',0,0,10)['range'], game.unit('ally','recon',0,0,1)['range'])
        self.assertEqual(friend['hp'], friend['max'])

    def test_destroyed_drone_emits_explosion_once(self):
        r = game.new_room('ffa'); r['tokens'][1:] = ['a', 'b']
        u = game.unit('enemy', 'recon', 700, 400); u['hp'] = 0
        r['units'] = [u]; r['last'] = time.monotonic() - .05
        game.tick(r)
        self.assertNotIn(u, r['units'])
        self.assertEqual([e['kind'] for e in r['events']].count('explosion'), 1)
        r['last'] = time.monotonic() - .05; game.tick(r)
        self.assertEqual([e['kind'] for e in r['events']].count('explosion'), 1)

    def test_points_capture_income_contest_and_recapture(self):
        r = game.new_room('ffa'); point = r['points'][0]
        ally = game.unit('ally', 'medic', point['x'], point['y'])
        enemy = game.unit('enemy', 'medic', point['x'], point['y'])
        r['units'] = [ally]
        game.update_points(r, 59)
        self.assertIsNone(point['owner'])
        self.assertEqual(point['capture_team'], 'ally')
        r['units'].append(enemy)
        game.update_points(r, 30)
        self.assertEqual(point['capture_time'], 59, 'contested capture pauses')
        self.assertTrue(point['capture_paused'])
        r['units'].remove(enemy)
        game.update_points(r, 1)
        self.assertEqual(point['owner'], 'ally')
        self.assertFalse(point['capture_paused'])
        before = r['credits'][0]
        game.update_points(r, 9.9); self.assertEqual(r['credits'][0], before)
        game.update_points(r, .1); self.assertEqual(r['credits'][0], before + 25)
        r['units'] = [enemy]
        game.update_points(r, 30)
        self.assertEqual(point['owner'], 'ally', 'ownership persists while being captured')
        r['units'] = []
        game.update_points(r, 1)
        self.assertEqual(point['capture_time'], 0, 'leaving resets progress')
        r['units'] = [enemy]
        game.update_points(r, 60)
        self.assertEqual(point['owner'], 'enemy')
        previous = r['credits'][1]
        game.update_points(r, 10)
        self.assertEqual(r['credits'][1], previous + 25)

    def test_friendly_team_defends_allied_point(self):
        r = game.new_room('team'); p = r['points'][0]; p['owner'] = 'ally'
        r['units'] = [game.unit('enemy', 'medic', p['x'], p['y'])]
        game.update_points(r, 70)
        self.assertEqual(p['owner'], 'ally')
        self.assertIsNone(p['capture_team'])
        r['units'].append(game.unit('third', 'medic', p['x'], p['y']))
        game.update_points(r, 60)
        self.assertEqual(p['owner'], 'ally', 'enemy cannot capture while ally defends')

    def test_ai_prioritizes_points_and_pays_for_production(self):
        r = game.new_room('coop'); r['tokens'][1] = 'human'
        r['elapsed'] = 1
        game.plan_ai(r)
        ai = [u for u in r['units'] if u['team'] == 'third']
        self.assertEqual(len(ai), 2)
        destinations = {(u['order']['x'], u['order']['y']) for u in ai}
        self.assertTrue(destinations.issubset({(p['x'], p['y']) for p in r['points']})); self.assertEqual(len(destinations),2)
        r['credits'][2] = 10; r['elapsed'] = 20; r['ai_next_spawn'] = 0; r['ai_next_plan'] = 100
        before = len(r['units']); game.ai_step(r)
        self.assertEqual(len(r['units']), before)
        self.assertEqual(r['credits'][2], 10)
        r['credits'][2] = 200; r['ai_next_spawn'] = 0
        r['hangars'].append(dict(team='third',x=600,y=200,hp=400,max=400,build_remaining=0))
        game.ai_step(r)
        self.assertEqual(len(r['units']), before + 1)
        self.assertEqual(r['credits'][2], 200 - game.COSTS[r['units'][-1]['type']])
        self.assertGreaterEqual(r['credits'][2], 0)

    def test_guard_engages_only_inside_zone_and_returns(self):
        r = game.new_room('ffa'); r['tokens'][1:] = ['a','b']
        guard = game.unit('ally','scout',400,300); guard['guard']={'x':400,'y':300,'radius':180}
        enemy = game.unit('enemy','medic',550,300); enemy['cool']=100
        r['units'] = [guard,enemy]; r['last']=time.monotonic()-.1
        game.tick(r)
        self.assertGreater(guard['x'],400, 'guard pursues intruder in its zone')
        enemy['x']=800; enemy['y']=300; enemy['hp']=enemy['max']
        before=guard['x']; r['last']=time.monotonic()-.1; game.tick(r)
        self.assertLess(guard['x'],before, 'guard returns to its center')
        self.assertEqual(enemy['hp'],enemy['max'], 'enemy outside zone is not attacked')

    def test_fuel_return(self):
        r = game.new_room('ffa'); r['tokens'][1:] = ['a', 'b']
        u = game.unit('ally', 'recon', 400, 400); u['fuel'] = 0
        u['order'] = {'x': 900, 'y': 400}; r['units'] = [u]
        before = game.dist(u, r['bases'][0]); r['last'] = time.monotonic() - .1
        game.tick(r)
        self.assertLess(game.dist(u, r['bases'][0]), before)
        self.assertIsNone(u['order'])
        self.assertTrue(u['moving'])
        self.assertNotEqual(u['facing'], 0)

if __name__ == '__main__': unittest.main()
