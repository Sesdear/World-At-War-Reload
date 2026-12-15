/** Engine checks for the visible interceptor projectile and its orientation. */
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
 static f visual() {
  for (Object o : f.a.toArray()) {
   f p = (f) o;
   if (p.g instanceof bh && "bmdVisual".equals(((bh) p.g).bh)) return p;
  }
  return null;
 }
 static f shot(j u, j enemy, float tx, float ty) {
  clearShots();
  u.x.j("bmdAmmo").a(u, 4);
  u.x.j("bmdSoloGate").a(u, 1);
  action(u, "bmdArm");
  f target = f.a(enemy, tx, ty, 20, 0);
  target.aE = g.a("bmdTarget");
  target.h = 1000; target.n = 500; target.o = 500;
  com.corrodinggames.rts.game.units.custom.b.k.a(u, u.x.e("bmdSolo"));
  return target;
 }
 static void run() { try {
  ScriptEngine.getInstance().getRoot().startNew("maps/skirmish/[p2]Big Island (2p).tmx");
  j u = make("bmdS400Deployed", 500, 500, 0);
  action(u, "bmdInitialize");
  com.corrodinggames.rts.gameFramework.l engine = com.corrodinggames.rts.gameFramework.l.B();
  for (int i = 0; i < 80; i++) { engine.by += 17; engine.bx++; u.a(1.0f); }
  j enemy = make("bmdS400", 800, 500, 1);

  f target = shot(u, enemy, 690, 500);
  check(!target.ej, "target_intact_before_update");
  for (Object o : f.a.toArray()) { f p = (f) o; if (p != target && !p.ej) p.a(1.0f); }
  f v = visual();
  check(v != null, "visual_spawned");
  check(v.S, "visual_visible");
  check(v.g.B != null, "visual_texture_loaded");
  check(v.g.B.p == 15 && v.g.B.q == 35, "visual_texture_15x35");
  check(Math.abs(v.x - 0.8f) < 0.001f, "visual_drawsize_0.8");
  check(v.aM, "visual_smoke_trail");
  check(Math.abs(v.eq) < 0.01f, "visual_launch_height_zero");
  float x0 = v.eo;
  v.a(1.0f);
  check(v.eo > x0, "visual_moves_toward_target");
  double expected = Math.toDegrees(Math.atan2(500.0 - v.ep, 690.0 - v.eo));
  double diff = Math.abs(v.aT - expected); if (diff > 180) diff = 360 - diff;
  check(diff < 1.0, "visual_nose_heading_east");
  int frames = 1;
  while (visual() != null && frames < 130) { f c = visual(); if (c != null) c.a(1.0f); frames++; }
  check(visual() == null, "visual_flight_ended_at_target");

  target = shot(u, enemy, 500, 360);
  for (Object o : f.a.toArray()) { f p = (f) o; if (p != target && !p.ej) p.a(1.0f); }
  v = visual();
  check(v != null, "visual_north_spawned");
  v.a(1.0f);
  expected = Math.toDegrees(Math.atan2(360.0 - v.ep, 500.0 - v.eo));
  diff = Math.abs(v.aT - expected); if (diff > 180) diff = 360 - diff;
  check(diff < 1.0, "visual_nose_heading_north");

  int hits = 0, misses = 0;
  for (int i = 0; i < 40 && (hits == 0 || misses == 0); i++) {
   target = shot(u, enemy, 600, 500);
   boolean hit = LogicBooleanLoader.parseBooleanBlock(u.x, "memory.bmdHit", false).read(u);
   for (Object o : f.a.toArray()) { f p = (f) o; if (p != target && !p.ej) p.a(1.0f); }
   check(target.ej == hit, "outcome_matches_roll_hit=" + hit);
   check(visual() != null, "visual_spawned_on_" + (hit ? "hit" : "miss"));
   if (hit) hits++; else misses++;
  }
  check(hits > 0 && misses > 0, "both_outcomes_exercised");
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
