/** Controlled tests in the installed engine. No reimplementation of RNG or combat. */
import com.corrodinggames.rts.game.units.custom.*;
import com.corrodinggames.rts.game.f;
import com.corrodinggames.rts.gameFramework.l;
public class BmdAcceptance extends BmdLive {
 static void clearShots(){for(Object p:f.a.toArray())((f)p).a();}
 static void frame(j u){l e=l.B();e.by+=17;e.bx++;u.a(1.0f);}
 static void settle(j u){for(int i=0;i<80;i++)frame(u);}
 static f target(j source,float x,float y,String tags){f p=f.a(source,x,y,20,0);p.aE=g.a(tags);p.h=1000;p.n=500;p.o=500;return p;}
 static int attempt(j u,j source,float distance,String tag,boolean expected){
  clearShots();
  return attemptExisting(u,target(source,u.eo+distance,u.ep,tag),expected);
 }
 static int attemptExisting(j u,f p,boolean expected){
  float before=num(u,"self.resource(type='bmdAmmo')");
  int frames=0;
  while(num(u,"self.resource(type='bmdAmmo')")==before && frames++<80) {
   frame(u);

  }
  if(!expected){check(num(u,"self.resource(type='bmdAmmo')")==before,"excluded_projectile");return 0;}
  if(num(u,"self.resource(type='bmdAmmo')")!=before-1){
   throw new AssertionError("No automatic shot: "+u.x.i+" enabled="+bool(u,"memory.bmdEnabled")+" gate="+num(u,"self.resource(type='bmdSoloGate')")+" radarGate="+num(u,"self.resource(type='bmdRadarGate')")+" ammo="+num(u,"self.resource(type='bmdAmmo')")+" assisted="+bool(u,"memory.bmdAssisted")+" dead="+u.bV+" hp="+u.cu+" targetDead="+p.ej+" time="+num(u,"self.timeAlive()"));
  }
  boolean hit=bool(u,"memory.bmdHit");
  if(hit){
   int flight=0;
   while(!p.ej && flight++<100){
    for(Object o:f.a.toArray()){f q=(f)o;if(q!=p)q.a(1.0f);}
   }
   if(!p.ej)throw new AssertionError("Hit interceptor did not reach target");
   for(Object o:f.a.toArray()){
    f q=(f)o;
    if(q.g instanceof bh && "bmdHit".equals(((bh)q.g).bh))throw new AssertionError("Hit interceptor remained after impact");
   }
  }else{
   // Remove the harmless expired miss logic projectile and spawn its display
   // projectile; the target must stay alive and untouched.
   for(Object o:f.a.toArray()){f q=(f)o;if(q!=p)q.a(1.0f);}
  }
  if(p.ej!=hit)throw new AssertionError("Hit/removal mismatch");
  return hit?1:0;
 }
 static void armed(j u,int capacity){
  clearShots();u.x.j("bmdAmmo").a(u,capacity);l.B().by+=3100;l.B().bx+=186;settle(u);
 }
 static void extraChecks(j u,j enemy){
  armed(u,4);attempt(u,u,100,"bmdTarget",false);
  check(num(u,"self.resource(type='bmdAmmo')")==4,"own_missile_excluded");
  armed(u,4);attempt(u,enemy,100,"bmdTarget",true);
  float after=num(u,"self.resource(type='bmdAmmo')");
  clearShots();f p=target(enemy,600,500,"bmdTarget");frame(u);
  check(num(u,"self.resource(type='bmdAmmo')")==after,"launch_interval_not_per_frame");
  clearShots();u.x.j("bmdAmmo").a(u,2);
  float deadline=num(u,"memory.bmdNextReload");
  while(num(u,"self.timeAlive()")<deadline-.1)frame(u);
  check(num(u,"self.resource(type='bmdAmmo')")==2,"reload_not_early");
  for(int i=0;i<100;i++)frame(u);
  check(num(u,"self.resource(type='bmdAmmo')")==3,"automatic_reload_one_round");
  for(int i=0;i<1000;i++)frame(u);
  check(num(u,"self.resource(type='bmdAmmo')")==4,"automatic_reload_capacity");
  // Use actual mod projectile definitions and native weapon creation. Position
  // them in the interception envelope to isolate interception from flight time.
  String[] names={"ATACMS","9K720","Hyper","tomahawk","harpoonOLD","harpoonpatrol","lrasm","penguin"};
  for(String name:names){
   bh definition=enemy.x.f(name);check(definition!=null,"weapon_definition_"+name);
   int hits=0;
   for(int i=0;i<20;i++){
    armed(u,4);f real=enemy.a(null,500,500,0,definition,0);real.eo=600;real.ep=500;real.eq=20;
    check(real.aE!=null,"weapon_has_tags_"+name);hits+=attemptExisting(u,real,true);
   }
   check(hits>0,"actual_mod_weapon_intercepted_"+name);
  }
  for(String id:new String[]{"nukeLauncherWest","nukeLauncherEast"}){
   j silo=make(id,800,500,1);int hits=0;float hp=u.cu;
   for(int i=0;i<40;i++){
    armed(u,4);f real=silo.a(null,500,500,silo.x.e("siloTop").e,null,0);real.eo=600;real.ep=500;real.eq=20;
    hits+=attemptExisting(u,real,true);
    check(u.cu==hp,"nuclear_interception_no_ground_damage");
   }
   check(hits>0,"actual_nuclear_weapon_intercepted_"+id);silo.ci();
  }
 }
 static void acceptance(){try{
  com.corrodinggames.librocket.scripts.ScriptEngine.getInstance().getRoot().startNew("maps/skirmish/[p2]Big Island (2p).tmx");
  j enemy=make("bmdS400",800,500,1);
  j radar=null;
  String[] ids={"bmdS400Deployed","bmdS500Deployed","bmdA135"};
  double[] chances={.30,.45,.60,.80,.90,.95};
  for(int mode=0;mode<2;mode++){
   if(mode==1){radar=make("bmdRadarRU",600,500,0);radar.x.j("power").a(radar,2000);action(radar,"bmdRadarInitialize");l.B().cc.a(radar);}
   for(int tier=0;tier<3;tier++){
    j u=make(ids[tier],500,500,0);action(u,"bmdInitialize");settle(u);
    check(u.x.e("bmdSolo").aC!=null && u.x.e("bmdRadar").aC!=null,"both_turrets_have_attempt_callback");
    check(bool(u,"memory.bmdAssisted")== (mode==1),"automatic_mode_"+mode+"_tier_"+(tier+1));
    check(Math.abs(u.m()-(mode==1?600:200))<.1,"automatic_range_"+mode+"_tier_"+(tier+1));
    int capacity=(tier+2)*2,hits=0,n=2000;
    // Separate targets; reset only the magazine and advance normal synchronized
    // engine time between trials. Native periodic actions, selection and RNG run.
    for(int trial=0;trial<n;trial++){
     clearShots();u.x.j("bmdAmmo").a(u,capacity);
     l.B().by+=3100;l.B().bx+=186;settle(u);
     try { hits+=attempt(u,enemy,mode==1?350:100,"bmdTarget",true); } catch(Throwable failure){System.out.println("FAILED TRIAL "+trial+" mode="+mode+" tier="+tier);throw failure;}
    }
    double observed=(double)hits/n, z=1.959963984540054;
    double center=(observed+z*z/(2*n))/(1+z*z/n);
    double half=z*Math.sqrt(observed*(1-observed)/n+z*z/(4*n*n))/(1+z*z/n);
    double expected=chances[mode*3+tier];
    System.out.println("FREQUENCY tier="+(tier+1)+" radar="+mode+" attempts="+n+" hits="+hits+" observed="+observed+" Wilson95=["+(center-half)+","+(center+half)+"] target="+expected);
    if(Math.abs(observed-expected)>0.05)throw new AssertionError("Frequency differs by >5 percentage points");
    u.x.j("bmdAmmo").a(u,capacity);l.B().by+=3100;settle(u);
    attempt(u,enemy,mode==1?650:250,"bmdTarget",false);
    attempt(u,enemy,100,"bmdCategoryArtillery",false);
    clearShots();action(u,"modDispose");
   }
  }
  j u=make("bmdS400Deployed",500,500,0);action(u,"bmdInitialize");settle(u);
  check(bool(u,"memory.bmdAssisted"),"automatic_support_before_destruction");
  radar.ci();l.B().cc.a(radar);settle(u);
  check(!bool(u,"memory.bmdAssisted") && u.m()==200,"automatic_support_lost_after_destruction");
  attempt(u,enemy,350,"bmdTarget",false);
  u.x.j("bmdAmmo").a(u,0);clearShots();attempt(u,enemy,100,"bmdTarget",false);
  check(num(u,"self.resource(type='bmdAmmo')")==0,"empty_magazine_no_shot");
  extraChecks(u,enemy);
  j other=make("bmdRadarRU",600,500,1);other.x.j("power").a(other,2000);action(other,"bmdRadarInitialize");settle(u);
  check(!bool(u,"memory.bmdAssisted"),"enemy_radar_excluded");
  j own=make("bmdRadarRU",600,500,0);own.x.j("power").a(own,2000);action(own,"bmdRadarInitialize");settle(u);
  check(bool(u,"memory.bmdAssisted") && u.m()==600,"radar_support_restored");
  action(own,"bmdRadarDisable");settle(u);
  check(!bool(u,"memory.bmdAssisted") && u.m()==200,"radar_disabled_no_support");
  action(own,"bmdRadarEnable");settle(u);
  check(bool(u,"memory.bmdAssisted"),"radar_enabled_support");
  own.x.j("power").a(own,-1);action(own,"bmdRadarRefresh");settle(u);
  check(!bool(u,"memory.bmdAssisted") && u.m()==200,"negative_net_power_no_support");
  own.x.j("power").a(own,0);action(own,"bmdRadarRefresh");settle(u);
  check(bool(u,"memory.bmdAssisted") && u.m()==600,"zero_net_power_sufficient_after_reservation");
  System.out.println("ACCEPTANCE COMPLETE normalUnitUpdateAttempts=12000");System.exit(0);
 }catch(Throwable t){t.printStackTrace();System.exit(3);}}
 public static void main(String[] args){l.aW=true;new Thread(()->{try{for(int i=0;i<180;i++){Thread.sleep(1000);if(com.corrodinggames.rts.game.units.custom.l.n("bmdS400Deployed")!=null && com.corrodinggames.librocket.scripts.ScriptEngine.getInstance()!=null){com.corrodinggames.librocket.scripts.ScriptEngine.getInstance().addRunnableToQueue(()->acceptance());return;}}System.exit(2);}catch(Throwable e){e.printStackTrace();}}).start();com.corrodinggames.rts.java.Main.main(args);}
}
