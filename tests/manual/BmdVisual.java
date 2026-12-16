/** Engine checks for synchronized visible BMD interceptor flight. */
import com.corrodinggames.rts.game.units.custom.*;
import com.corrodinggames.rts.game.units.custom.logicBooleans.*;
import com.corrodinggames.librocket.scripts.*;
import com.corrodinggames.rts.game.f;

public class BmdVisual {
 static void check(boolean value, String test) {
  System.out.println("CHECK " + test + "=" + value);
  if (!value) throw new AssertionError(test);
 }
 static void action(j u, String id) {
  u.a(u.x.h(id), new android.graphics.PointF(u.eo + 100, u.ep), null, 0);
 }
 static j make(String id, float x, float y, int team) {
  j u = (j) l.n(id).a();
  u.eo = x; u.ep = y; u.Q(team);
  com.corrodinggames.rts.game.n.c(u);
  u.a(1.0f);
  com.corrodinggames.rts.gameFramework.l.B().cc.a(u);
  return u;
 }
 static void clearShots() {
  for (Object o : f.a.toArray()) ((f) o).a();
 }
 static f byName(String name) {
  for (Object o : f.a.toArray()) {
   f p = (f) o;
   if (p.g instanceof bh && name.equals(((bh) p.g).bh)) return p;
  }
  return null;
 }
 static boolean hit(j u) {
  return LogicBooleanLoader.parseBooleanBlock(u.x, "memory.bmdHit", false).read(u);
 }
 static float num(j u, String s) {
  return LogicBooleanLoader.parseNumberBlock(u.x, s).readNumber(u);
 }
 static void arm(j u) {
  u.x.j("bmdAmmo").a(u, 4);
  u.x.j("bmdSoloGate").a(u, 1);
  action(u, "bmdArm");
 }
 static f target(j enemy, float x, float y) {
  f p = f.a(enemy, x, y, 20, 0);
  p.aE = g.a("bmdTarget");
  p.h = 1000; p.n = 500; p.o = 500;
  return p;
 }
 static f shot(j u, j enemy, float tx, float ty) {
  clearShots();
  arm(u);
  f t = target(enemy, tx, ty);
  com.corrodinggames.rts.game.units.custom.b.k.a(u, u.x.e("bmdSolo"));
  return t;
 }
 static f shotHit(j u, j enemy, float tx, float ty) {
  for (int i = 0; i < 80; i++) {
   f t = shot(u, enemy, tx, ty);
   if (hit(u)) return t;
   for (Object o : f.a.toArray()) ((f) o).a(1.0f);
  }
  throw new AssertionError("no hit roll");
 }
 static f shotMiss(j u, j enemy, float tx, float ty) {
  for (int i = 0; i < 80; i++) {
   f t = shot(u, enemy, tx, ty);
   if (!hit(u)) return t;
   for (Object o : f.a.toArray()) ((f) o).a(1.0f);
  }
  throw new AssertionError("no miss roll");
 }
 static void stepExcept(f keep, float dx, float dy, boolean moveKeep) {
  if (moveKeep) { keep.eo += dx; keep.ep += dy; }
  for (Object o : f.a.toArray()) {
   f p = (f) o;
   if (p != keep) p.a(1.0f);
  }
 }
 static float distance(f a, f b) {
  float dx = a.eo - b.eo, dy = a.ep - b.ep;
  return (float) Math.sqrt(dx * dx + dy * dy);
 }
 static void run() { try {
  ScriptEngine.getInstance().getRoot().startNew("maps/skirmish/[p2]Big Island (2p).tmx");
  j u = make("bmdS400Deployed", 500, 500, 0);
  action(u, "bmdInitialize");
  com.corrodinggames.rts.gameFramework.l engine = com.corrodinggames.rts.gameFramework.l.B();
  for (int i = 0; i < 80; i++) { engine.by += 17; engine.bx++; u.a(1.0f); }
  j enemy = make("bmdS400", 800, 500, 1);

  // Successful roll: the native interceptor itself must fly to the live target.
  f target = shotHit(u, enemy, 650, 500);
  check(!target.ej, "hit_target_intact_at_launch");
  f interceptor = byName("bmdHit");
  check(interceptor != null, "hit_native_interceptor_spawned");
  // The native interceptor and its template are the same visible object.
  check(Math.abs(interceptor.eq + 16.0f) < 0.01f, "hit_interceptor_native_launch_height");
  check(!interceptor.A, "hit_native_interceptor_not_instant");
  check(interceptor.S, "hit_interceptor_visible");
  check(interceptor.g.B != null, "hit_interceptor_texture_loaded");
  check(interceptor.g.B.p == 15 && interceptor.g.B.q == 35, "hit_interceptor_texture_15x35");
  check(Math.abs(interceptor.x - 0.8f) < 0.001f, "hit_interceptor_drawsize_0.8");
  check(interceptor.aM, "hit_interceptor_smoke_trail");
  check(byName("bmdVisual") == null, "hit_no_separate_decoy_visual");
  float previousDistance = distance(interceptor, target);
  float previousX = interceptor.eo;
  int frames = 0;
  while (target.ej == false && frames < 40) {
   for (Object o : f.a.toArray()) {
    f p = (f) o;
    if (p != target) p.a(1.0f);
   }
   frames++;
   if (!target.ej) {
    f current = byName("bmdHit");
    if (current != null) {
     float d = distance(current, target);
     check(d <= previousDistance + 0.01f, "hit_flight_closes_on_target");
     previousDistance = d;
     check(current.eo > previousX, "hit_flight_moves_toward_target");
     previousX = current.eo;
    }
   }
  }
  check(target.ej, "hit_target_destroyed_by_collision");
  check(frames > 1, "hit_flight_takes_multiple_frames");
  check(byName("bmdHit") == null, "hit_interceptor_removed_at_impact");
  check(byName("bmdVisual") == null, "hit_no_leftover_visual");

  // Fast target moving away at the fastest bmdTarget speed 16.
  target = shotHit(u, enemy, 600, 500);
  interceptor = byName("bmdHit");
  previousDistance = distance(interceptor, target);
  frames = 0;
  while (target.ej == false && frames < 80) {
   stepExcept(target, 16.0f, 0.0f, true);
   frames++;
  }
  check(target.ej, "fast_moving_target_still_intercepted");
  check(frames < 40, "fast_target_caught_by_faster_interceptor");
  check(byName("bmdHit") == null, "moving_target_no_leftover_interceptor");

  // Failed roll: harmless logic projectile; display-only visual ends at the
  // recorded target point and never removes or damages the target.
  target = shotMiss(u, enemy, 650, 500);
  check(!target.ej, "miss_target_alive_at_launch");
  check(byName("bmdMiss") != null, "miss_native_interceptor_spawned");
  check(byName("bmdVisual") == null, "miss_visual_not_spawned_before_update");
  for (Object o : f.a.toArray()) {
   f p = (f) o;
   if (p != target) p.a(1.0f);
  }
  check(!target.ej, "miss_target_alive_after_shot_update");
  f visual = byName("bmdVisual");
  check(visual != null, "miss_display_visual_spawned");
  check(visual.S && visual.g.B != null && visual.g.B.p == 15 && visual.g.B.q == 35,
        "miss_visual_texture_15x35_visible");
  check(visual.aM, "miss_visual_smoke_trail");
  check(Math.abs(visual.eq) < 0.01f, "miss_visual_launch_height_zero");
  float startX = visual.eo;
  for (Object o : f.a.toArray()) {
   f p = (f) o;
   if (p != target && p != visual) p.a(1.0f);
  }
  visual.a(1.0f);
  check(visual.eo > startX, "miss_visual_moves_toward_target");
  frames = 1;
  while (byName("bmdVisual") != null && frames < 100) {
   stepExcept(target, 0.0f, 0.0f, false);
   frames++;
  }
  check(byName("bmdVisual") == null, "miss_visual_removed_at_target_point");
  check(byName("bmdMiss") == null, "miss_logic_projectile_removed");
  check(!target.ej, "miss_target_remains_alive");
  check(frames < 100, "miss_visual_not_left_flying");

  // Two launchers intercept simultaneously without duplicate or stray shots.
  j u2 = make("bmdS400Deployed", 800, 260, 0);
  action(u2, "bmdInitialize");
  for (int i = 0; i < 80; i++) { engine.by += 17; engine.bx++; u2.a(1.0f); }
  boolean simultaneous = false;
  for (int attempt = 0; attempt < 120 && !simultaneous; attempt++) {
   clearShots();
   arm(u); arm(u2);
   f t1 = target(enemy, 600, 500);
   f t2 = target(enemy, 900, 260);
   com.corrodinggames.rts.game.units.custom.b.k.a(u, u.x.e("bmdSolo"));
   com.corrodinggames.rts.game.units.custom.b.k.a(u2, u2.x.e("bmdSolo"));
   if (!hit(u) || !hit(u2)) {
    for (Object o : f.a.toArray()) {
     f p = (f) o;
     if (p != t1 && p != t2) p.a(1.0f);
    }
    continue;
   }
   for (int i = 0; i < 80 && (!t1.ej || !t2.ej); i++) {
    for (Object o : f.a.toArray()) {
     f p = (f) o;
     if (p != t1 && p != t2) p.a(1.0f);
    }
   }
   for (Object o : f.a.toArray()) {
    f p = (f) o;
    if (p.g instanceof bh && "bmdHit".equals(((bh) p.g).bh)) throw new AssertionError("stray simultaneous interceptor");
   }
   check(t1.ej && t2.ej, "simultaneous_launchers_both_intercept");
   simultaneous = true;
  }
  check(simultaneous, "simultaneous_both_rolls_hit_exercised");

  // Real nuke projectile from the mod's silo: it moves while the native
  // interceptor homes to it, and dies only on the interceptor's impact frame.
  j silo = make("nukeLauncherWest", 800, 500, 1);
  boolean realNuke = false;
  for (int attempt = 0; attempt < 60 && !realNuke; attempt++) {
   clearShots();
   engine.by += 3100; engine.bx += 186;
   arm(u);
   f nuke = silo.a(null, 200, 500, silo.x.e("siloTop").e, null, 0);
   nuke.aE = g.a("bmdTarget");
   boolean fired = false, hit = false;
   float fireX = nuke.eo, fireY = nuke.ep;
   for (int i = 0; i < 400 && !fired; i++) {
    engine.by += 17; engine.bx++;
    u.a(1.0f);
    for (Object o : f.a.toArray()) {
     f p = (f) o;
     if (!p.ej) p.a(1.0f);
    }
    if (num(u, "self.resource(type='bmdAmmo')") < 4) {
     fired = true;
     hit = hit(u);
    }
   }
   if (!fired) { System.out.println("DETAIL real_nuke_no_fire attempts=" + attempt); clearShots(); continue; }
   if (!hit) { clearShots(); continue; }
   check(!nuke.ej, "real_nuke_intact_when_visible_interceptor_launched");
   f live = byName("bmdHit");
   check(live != null && live.S && live.g.B != null, "real_nuke_visible_native_interceptor");
   float previousNukeDistance = distance(live, nuke);
   int flight = 0;
   while (!nuke.ej && flight < 100) {
    engine.by += 17; engine.bx++;
    u.a(1.0f);
    for (Object o : f.a.toArray()) {
     f p = (f) o;
     if (!p.ej) p.a(1.0f);
    }
    flight++;
    if (!nuke.ej) {
     f current = byName("bmdHit");
     if (current != null) {
      float d = distance(current, nuke);
      check(d <= previousNukeDistance + 0.01f, "real_nuke_homing_closes_distance");
      previousNukeDistance = d;
     }
    }
   }
   check(nuke.ej, "real_nuke_destroyed_on_interceptor_impact");
   check(flight > 0, "real_nuke_flight_has_visible_frames");
   check(Math.abs(nuke.eo - fireX) + Math.abs(nuke.ep - fireY) > 0.01f,
         "real_nuke_moved_during_flight");
   check(byName("bmdHit") == null, "real_nuke_no_leftover_interceptor");
   check(byName("bmdMiss") == null, "real_nuke_no_decoy_projectile");
   realNuke = true;
  }
  check(realNuke, "real_nuke_hit_trial_completed");

  System.out.println("BMD VISUAL COMPLETE");
  System.exit(0);
 } catch (Throwable t) { t.printStackTrace(); System.exit(3); } }
 public static void main(String[] args) {
  com.corrodinggames.rts.gameFramework.l.aW = true;
  new Thread(() -> { try {
   for (int i = 0; i < 180; i++) {
    Thread.sleep(1000);
    if (l.n("bmdS400Deployed") != null && ScriptEngine.getInstance() != null) {
     ScriptEngine.getInstance().addRunnableToQueue(() -> run());
     return;
    }
   }
   System.err.println("PROBE timeout");
   System.exit(2);
  } catch (Throwable e) { e.printStackTrace(); } }).start();
  com.corrodinggames.rts.java.Main.main(args);
 }
}
