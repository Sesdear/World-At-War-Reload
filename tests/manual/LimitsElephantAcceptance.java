/** Native 1.15p9 queue/count/animation acceptance, isolated from other mods.
 * Controlled unit updates are not a visual or network lockstep test. */
import java.util.*;
import java.lang.reflect.*;
import com.corrodinggames.rts.game.units.custom.j;
import com.corrodinggames.rts.game.units.am;
import com.corrodinggames.rts.game.f;
import com.corrodinggames.rts.gameFramework.l;
import com.corrodinggames.librocket.scripts.ScriptEngine;

public class LimitsElephantAcceptance extends ArsenalAcceptance {
 static Object button(j producer,String id)throws Exception{
  Class<?> actionType=Class.forName("com.corrodinggames.rts.game.units.a.s");
  Object target=com.corrodinggames.rts.game.units.custom.l.n(id);
  for(Object object:producer.N())for(String method:new String[]{"i","y","E"})
   if(actionType.getMethod(method).invoke(object)==target)return object;
  throw new AssertionError("Missing production button "+producer.x.i()+" -> "+id);
 }
 static float count(j u,String tag){return num(u,"numberOfUnitsInTeam(withTag='"+tag+"',incompleteBuildings=true,factoryQueue=true)");}
 static boolean available(j u,String id)throws Exception{return (Boolean)Class.forName("com.corrodinggames.rts.game.units.a.s").getMethod("a",am.class,boolean.class).invoke(button(u,id),u,false);}
 static void enqueue(j u,Object action,boolean cancel)throws Exception{j.class.getMethod("a",Class.forName("com.corrodinggames.rts.game.units.a.s"),boolean.class).invoke(u,action,cancel);}
 static void add(j u,String id)throws Exception{
  fund(u);check(available(u,id),"queue_available_"+id);enqueue(u,button(u,id),false);
 }
 static void finish(j... producers){
  for(int tick=0;tick<20000;tick++){
   boolean busy=false;
   // A newly queued action becomes the current item on its first update.
   for(j u:producers){frame(u);if(u.dw()!=null)busy=true;}
   if(!busy)return;
  }
  throw new AssertionError("Production did not finish");
 }
 static void reset(){
  ScriptEngine.getInstance().getRoot().startNew("maps/skirmish/[p2]Big Island (2p).tmx");
  // This controlled harness advances units, not the global match loop that
  // normally initializes player population caps. Keep that unrelated cap high.
  l.B().bB=1000;l.B().bC=1000;com.corrodinggames.rts.game.n.X();
 }
 static List<j> tagged(String tag){
  List<j> result=new ArrayList<>();
  for(Object o:am.bE.toArray())if(o instanceof j){j u=(j)o;if(!u.bV&&!u.ej&&u.bX.k==0&&bool(u,"self.tags(includes='"+tag+"')"))result.add(u);}
  return result;
 }
 static void supply(boolean air)throws Exception{
  reset();String tag=air?"supplyhelo":"suppliertruck";
  j a=make(air?"supplypostUS":"hqus",1100,1100,0);
  j b=make(air?"supplypostRU":"hqIND",1500,1100,0);
  String one=air?"US_heloworker":"supplytruckwestkaki",two=air?"RU_heloworker":"supplytruckeastkaki";
  fund(a);fund(b);
  check(count(a,tag)==0,"initial_count_"+tag);
  for(int i=0;i<20;i++){
   add(i%2==0?a:b,i%2==0?one:two);
   System.out.println("QUEUE expected="+(i+1)+" actual="+count(a,tag)+" live="+tagged(tag).size());
   check(count(a,tag)==i+1,"shared_queue_reservation_"+tag+"_"+(i+1));
  }
  check(!available(a,one)&&!available(b,two),"twenty_first_blocked_across_factories_"+tag);
  enqueue(a,button(a,one),true);frame(a);
  check(count(a,tag)==19&&available(b,two),"cancel_releases_reservation_"+tag);add(a,one);
  j opponent=make(air?"supplypostUS":"hqus",1800,1100,1);fund(opponent);
  check(available(opponent,one)&&count(opponent,tag)==0,"independent_player_"+tag);
  finish(a,b);check(count(a,tag)==20&&tagged(tag).size()==20,"twenty_finished_"+tag);
  j destroyed=tagged(tag).get(0);destroyed.cu=0;frame(destroyed);
  check(destroyed.bV&&count(a,tag)==19&&available(a,one),"destruction_releases_"+tag);
  // Supply vehicles have no Dispose button. Exercise native deletion separately.
  remove(tagged(tag).get(0));check(count(a,tag)==18,"native_removal_releases_"+tag);
  check(count(a,air?"suppliertruck":"supplyhelo")==0,"ground_air_independent_"+tag);
 }
 static void bmd()throws Exception{
  reset();j a=make("RU_ModernFactory",1100,1100,0),b=make("IS_ModernFactory",1500,1100,0);
  String[] ids={"bmdS300V4","bmdS300V4","bmdS300V4","bmdArrow2","bmdArrow2","bmdArrow2","bmdArrow3","bmdArrow3","bmdArrow3","bmdArrow3"};
  fund(a);fund(b);
  for(int i=0;i<ids.length;i++){add(i<3?a:b,ids[i]);check(count(a,"missileDefense")==i+1,"bmd_mixed_tier_queue_"+(i+1));}
  check(!available(a,"bmdS500")&&!available(b,"bmdArrow2"),"eleventh_bmd_blocked");
  j p=make("PatriotUS",600,500,0);fund(p);
  check(!p.x.h("bmdPAC3Upgrade").a(p,false),"upgrade_blocked_at_ten");
  j radar=make("bmdRadarISR",500,500,0);check(count(a,"missileDefense")==10,"radars_and_ordinary_aa_excluded");
  finish(a,b);check(count(a,"missileDefense")==10&&tagged("missileDefense").size()==10,"ten_bmd_finished");
  j u=tagged("missileDefense").get(0);u.eo=600;u.ep=500;action(u,"bmdInitialize");
  action(u,"bmdDeploy");check(u.bI()&&count(a,"missileDefense")==10,"deploy_keeps_single_slot");
  radar.x.j("power").a(radar,2000);action(radar,"bmdRadarInitialize");settle(u);
  check(bool(u,"memory.bmdAssisted")&&count(a,"missileDefense")==10,"supported_state_keeps_single_slot");
  action(radar,"bmdRadarDisable");settle(u);check(!bool(u,"memory.bmdAssisted")&&count(a,"missileDefense")==10,"autonomous_state_keeps_single_slot");
  action(u,"bmdUndeploy");check(!u.bI()&&count(a,"missileDefense")==10,"undeploy_keeps_single_slot");
  action(u,"modDispose");l.B().cc.a(u);check(count(a,"missileDefense")==9,"bmd_disposal_frees_slot");
  check(p.x.h("bmdPAC3Upgrade").a(p,false),"upgrade_enabled_at_nine");
  p.a(p.x.h("bmdPAC3Upgrade"),false);frame(p);
  check(count(a,"missileDefense")==10&&!available(b,"bmdArrow3"),"upgrade_reserves_last_slot");
  finish(p);check(count(a,"missileDefense")==10&&p.x.i().equals("bmdPatriotPAC3"),"upgrade_replaces_reservation_once");
  j national=make("ars_IND_bmdS500",700,500,0);check(count(a,"missileDefense")==11,"national_same_counter");remove(national);
  j opponent=make("RU_ModernFactory",1800,1100,1);fund(opponent);check(available(opponent,"bmdS400"),"bmd_independent_players");
 }
 static void supplyTogether()throws Exception{
  reset();j ground=make("hqus",1100,1100,0),air=make("supplypostUS",1500,1100,0);
  // Forty commands in one game tick: both independent limits can be filled.
  for(int i=0;i<20;i++){add(ground,"supplytruckwestkaki");add(air,"US_heloworker");}
  check(count(ground,"suppliertruck")==20&&count(air,"supplyhelo")==20,"same_tick_twenty_ground_and_twenty_air");
  check(!available(ground,"supplytruckwestkaki")&&!available(air,"US_heloworker"),"same_tick_both_twenty_first_blocked");
  finish(ground,air);
  System.out.println("TOGETHER trucks="+tagged("suppliertruck").size()+" helicopters="+tagged("supplyhelo").size()+" counted="+count(ground,"suppliertruck")+","+count(air,"supplyhelo"));
  check(tagged("suppliertruck").size()==20&&tagged("supplyhelo").size()==20,"twenty_ground_and_twenty_air_alive_together");
 }
 static void modern()throws Exception{
  reset();make("heavybarracksIND",1200,1200,0);make("IND_lightfactory",1350,1200,0);
  j engineer=make("RoverIND",1000,1000,0);fund(engineer);
  for(int i=0;i<12;i++)make("IND_ModernFactory",1000+i*80,1500,0);
  check(available(engineer,"IND_ModernFactory"),"modern_factory_available_above_old_cap");
 }
 static String animation(j u){return u.b.a==null?"none":u.b.a.a;}
 static void elephant()throws Exception{
  reset();j barracks=make("heavybarracksIND",1100,1100,0);queue(barracks,"warElephantIND");
  j u=make("warElephantIND",600,500,0);check(u.dT!=null&&u.dT.length==11,"elephant_native_components");
  Set<String> idle=new HashSet<>();
  for(int i=0;i<240;i++){frame(u);idle.add(String.format(Locale.ROOT,"%.3f %.3f",u.dT[7].p,u.dT[7].r));}
  check(animation(u).equals("idle")&&idle.size()>30,"idle_interpolates_trunk_and_ears");
  // Use native movement waypoint/update; no manual animation requests.
  u.ao().a(1000,500);float start=u.eo;Set<String> legs=new HashSet<>();boolean walking=false,sync=true;
  for(int i=0;i<400;i++){
   // Normally the match loop services asynchronous path requests each tick.
   l.B().bU.b(1.0f);frame(u);walking|=animation(u).equals("walk");
   if(animation(u).equals("walk")){
    legs.add(String.format(Locale.ROOT,"%.3f %.3f",u.dT[0].q,u.dT[1].q));
    sync&=Math.abs(u.dT[9].q-u.dT[10].q)<.01;
   }
  }
  System.out.println("ELEPHANT walk="+walking+" poses="+legs.size()+" x="+start+"->"+u.eo+" animation="+animation(u)+" speed="+u.cf+" movable="+u.I()+" waypoint="+u.ar());
  check(walking&&legs.size()>30&&u.eo>start+10,"walking_native_movement_and_interpolation");
  check(sync,"riders_stay_with_platform_during_walk");
  u.az();j enemy=make("riflemanUS",u.eo+70,u.ep,1);clearShots();
  for(int turret=0;turret<3;turret++){
   int before=f.a.size();u.a(enemy,turret);
   check(f.a.size()>before&&animation(u).equals("fire"),"rider_actual_rifle_and_recoil_"+turret);
  }
  check(Objects.equals(u.x.f("rifle").b,enemy.x.f("rifle").b),"shared_rifle_projectile");
  u.cu=0;frame(u);check(u.bV,"elephant_death");
  String dead=animation(u);float pose=u.dT[7].p;
  for(int i=0;i<240;i++)frame(u);
  check(!animation(u).equals("walk")&&!animation(u).equals("idle")&&u.dT[7].p==pose,"death_stops_looping_animation");
  System.out.println("ELEPHANT nativeIdlePoses="+idle.size()+" nativeWalkPoses="+legs.size()+" deathAnimation="+dead);
 }
 static void runLimits(){try{
  modern();supply(false);supply(true);supplyTogether();bmd();elephant();
  System.out.println("LIMITS ELEPHANT COMPLETE");System.exit(0);
 }catch(Throwable failure){failure.printStackTrace();System.exit(3);}}
 public static void main(String[] args){l.aW=true;new Thread(()->{try{
  for(int i=0;i<180;i++){Thread.sleep(1000);if(com.corrodinggames.rts.game.units.custom.l.n("warElephantIND")!=null&&ScriptEngine.getInstance()!=null){ScriptEngine.getInstance().addRunnableToQueue(()->runLimits());return;}}
  System.exit(2);
 }catch(Throwable e){e.printStackTrace();System.exit(3);}}).start();com.corrodinggames.rts.java.Main.main(args);}
}
