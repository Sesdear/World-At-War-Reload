/** Steam Rusted Warfare 1.15 build #28: manual engine smoke test, not a match/replay. */
import com.corrodinggames.rts.game.units.custom.*;
import com.corrodinggames.rts.game.units.custom.logicBooleans.*;
import com.corrodinggames.librocket.scripts.*;
public class BmdLive {
 static float num(j u,String s){return LogicBooleanLoader.parseNumberBlock(u.x,s).readNumber(u);}
 static boolean bool(j u,String s){return LogicBooleanLoader.parseBooleanBlock(u.x,s,false).read(u);}
 static void action(j u,String id){u.a(u.x.h(id),new android.graphics.PointF(u.eo+100,u.ep),null,0);}
 static j make(String id,float x,float y,int team){j u=(j)l.n(id).a();u.eo=x;u.ep=y;u.Q(team);com.corrodinggames.rts.game.n.c(u);u.a(1.0f);com.corrodinggames.rts.gameFramework.l.B().cc.a(u);return u;}
 static void check(boolean value, String test){System.out.println("CHECK "+test+"="+value); if(!value)throw new AssertionError(test);}
 static void nextPhase(j u){
  action(u,"bmdInitialize");
  System.out.println("DETAIL mobile building="+u.bI()+" enabled="+bool(u,"memory.bmdEnabled")+" radius="+u.m()); check(!u.bI() && !bool(u,"memory.bmdEnabled"),"starts_mobile_inactive");
  check(Math.abs(u.m())<0.1,"mobile_radius_zero");
  float x=0,y=0;
  outer: for(int i=440;i<=660;i+=20) for(int j=440;j<=660;j+=20){
    u.eo=i;u.ep=j;
    if(bool(u,"self.isOverPassableTile(type='BUILDING')")){x=i;y=j;break outer;}
  }
  check(x!=0,"free_ground");
  u.eo=-1000;u.ep=-1000;action(u,"bmdDeploy");check(!u.bI(),"reject_outside_map");
  u.eo=x;u.ep=y;
  com.corrodinggames.rts.gameFramework.l engine=com.corrodinggames.rts.gameFramework.l.B();
  u.bz=engine.by-4000;
  int ageOrigin=u.bz;
  check(num(u,"self.timeAlive()")>=4 && !u.x.aI,"mobile_counts_and_is_aged");
  u.o(700f);
  u.x.j("bmdAmmo").a(u,2);
  Object team=u.bX;
  float deadline=num(u,"memory.bmdNextReload")-num(u,"self.timeAlive()");
  action(u,"bmdDeploy");
  check(u.bI() && u.x==l.n("bmdS400Deployed") && bool(u,"memory.bmdEnabled"),"deploy_is_building");
  check(u.bz==ageOrigin && !u.x.aI,"deployed_counts_and_retains_age");
  check(Math.abs(u.cu-700f)<0.01 && u.bX==team && num(u,"self.resource(type='bmdAmmo')")==2,"deploy_preserves_state");
  check(Math.abs(num(u,"memory.bmdNextReload")-num(u,"self.timeAlive()")-deadline)<0.01,"deploy_preserves_reload");
  check(Math.abs(u.m()-200)<0.1,"autonomous_range_200");
  j conflict=make("bmdS400",x,y,0);
  action(conflict,"bmdInitialize");
  action(conflict,"bmdDeploy");
  check(!conflict.bI(),"reject_occupied_building_tile");
  action(conflict,"modDispose");
  check(conflict.bV || conflict.ej,"dispose_mobile");
  action(u,"bmdUndeploy");
  check(!u.bI() && u.x==l.n("bmdS400") && !bool(u,"memory.bmdEnabled"),"undeploy_is_mobile");
  check(Math.abs(u.cu-700f)<0.01 && u.bX==team && num(u,"self.resource(type='bmdAmmo')")==2,"undeploy_preserves_state");
  check(Math.abs(num(u,"memory.bmdNextReload")-num(u,"self.timeAlive()")-deadline)<0.01,"undeploy_preserves_reload");
  action(u,"bmdDeploy");check(u.bI(),"deploy_again");
  u.eo=500;u.ep=500;
  j radar=make("bmdRadarRU",600,500,0);
  radar.x.j("power").a(radar,2000);
  action(radar,"bmdRadarInitialize");
  engine.cc.a(radar);
  System.out.println("DETAIL radar power="+num(radar,"self.resource(type='power')")+" enabled="+bool(radar,"memory.radarEnabled")+" completed="+bool(radar,"self.completed")+" tag="+bool(radar,"self.tags(includes='bmdRadarOnline')"));
  action(u,"bmdRefreshRadar");
  check(bool(u,"memory.bmdAssisted") && Math.abs(u.m()-600)<0.1,"radar_range_600");
  j source=make("bmdS400",850,500,1);
  u.x.j("bmdAmmo").a(u,4);
  action(u,"bmdArm");
  com.corrodinggames.rts.game.f t=com.corrodinggames.rts.game.f.a(source,850,500,20,0);
  t.aE=g.a("bmdTarget");t.h=1000;t.n=500;t.o=500;
  com.corrodinggames.rts.game.units.custom.b.k.a(u,u.x.e("bmdRadar"));
  check(num(u,"self.resource(type='bmdAmmo')")==3,"radar_allows_attempt_beyond_200");
  radar.ci();engine.cc.a(radar);
  action(u,"bmdRefreshRadar");
  check(!bool(u,"memory.bmdAssisted") && Math.abs(u.m()-200)<0.1,"radar_removal_returns_200");
  u.x.j("bmdAmmo").a(u,4);u.x.j("bmdSoloGate").a(u,1);
  com.corrodinggames.rts.game.units.custom.b.k.a(u,u.x.e("bmdSolo"));
  check(num(u,"self.resource(type='bmdAmmo')")==4,"autonomous_excludes_distant_target");
  u.x.j("bmdAmmo").a(u,2);
  u.bz=engine.by-(int)((num(u,"memory.bmdNextReload")+1)*1000);
  action(u,"bmdReload");
  check(num(u,"self.resource(type='bmdAmmo')")==3,"reload_restores_one_round");
  action(u,"bmdReload");
  check(num(u,"self.resource(type='bmdAmmo')")==3,"reload_not_repeatable_immediately");

 }
 static void run(){try{
  ScriptEngine.getInstance().getRoot().startNew("maps/skirmish/[p2]Big Island (2p).tmx");
  j u=make("bmdS400",500,500,0);j enemy=make("bmdS400",600,500,1);
  nextPhase(u);
  action(u,"bmdInitialize");action(u,"bmdArm");
  System.out.println("PROBE initial ammo="+num(u,"self.resource(type='bmdAmmo')")+" gate="+num(u,"self.resource(type='bmdSoloGate')")+" enabled="+bool(u,"memory.bmdEnabled"));
  int hits=0,rolls=0;
  for(int z=0;z<100;z++){
   Object[] old=com.corrodinggames.rts.game.f.a.toArray();for(Object o:old)((com.corrodinggames.rts.game.f)o).a();
   u.x.j("bmdAmmo").a(u,4);u.x.j("bmdSoloGate").a(u,1);
   com.corrodinggames.rts.game.f p=com.corrodinggames.rts.game.f.a(enemy,600,500,20,0);p.aE=g.a("bmdTarget");p.h=1000;p.n=500;p.o=500;
   com.corrodinggames.rts.game.units.custom.b.k.a(u,u.x.e("bmdSolo"));
   boolean hit=bool(u,"memory.bmdHit");if(hit)rolls++;
   // The int overload a(1) selects a sprite; the float overload advances simulation.
   if(hit){
    for(int flight=0;flight<100 && !p.ej;flight++){
     Object[] arr=com.corrodinggames.rts.game.f.a.toArray();for(Object o:arr){com.corrodinggames.rts.game.f q=(com.corrodinggames.rts.game.f)o;if(q!=p)q.a(1.0f);}
    }
    if(!p.ej)throw new AssertionError("Hit interceptor did not reach target at shot " + z);
   }else{
    Object[] arr=com.corrodinggames.rts.game.f.a.toArray();for(Object o:arr){com.corrodinggames.rts.game.f q=(com.corrodinggames.rts.game.f)o;if(q!=p)q.a(1.0f);}
   }
   if(p.ej)hits++;
   if (p.ej != hit || num(u,"self.resource(type='bmdAmmo')") != 3)
    throw new AssertionError("Unexpected removal or ammunition at shot " + z);
   System.out.println("PROBE shot="+z+" ammo="+num(u,"self.resource(type='bmdAmmo')")+" hit="+hit+" roll="+num(u,"memory.bmdRoll")+" targetRemoved="+p.ej+" life="+p.h);
  }
  action(u,"modDispose");
  check(u.bV || u.ej,"dispose_deployed");
  System.out.println("PROBE SUMMARY nativeShots=100 acceptedRolls="+rolls+" destroyed="+hits);
  System.exit(0);
 }catch(Throwable t){t.printStackTrace();System.exit(3);}}
 public static void main(String[] args){com.corrodinggames.rts.gameFramework.l.aW=true;new Thread(()->{try{for(int i=0;i<180;i++){Thread.sleep(1000);if(l.n("bmdS400Deployed")!=null && ScriptEngine.getInstance()!=null){ScriptEngine.getInstance().addRunnableToQueue(()->run());return;}}System.err.println("PROBE timeout");System.exit(2);}catch(Throwable e){e.printStackTrace();}}).start();com.corrodinggames.rts.java.Main.main(args);}
}
