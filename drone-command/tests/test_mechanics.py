import importlib.util
import pathlib
import time
import unittest

spec = importlib.util.spec_from_file_location('server', pathlib.Path(__file__).parents[1] / 'server.py')
game = importlib.util.module_from_spec(spec)
spec.loader.exec_module(game)

class MechanicsTest(unittest.TestCase):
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
