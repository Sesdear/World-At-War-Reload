/** Actual RW 1.15 loader, production queues, conversions and nuclear projectiles.
 * Controlled engine test, not a visual match or network/multiplayer test. */
import java.nio.file.*;
import java.util.*;
import com.corrodinggames.rts.game.units.custom.j;
import com.corrodinggames.rts.game.f;
import com.corrodinggames.rts.gameFramework.l;
import com.corrodinggames.librocket.scripts.ScriptEngine;

public class ArsenalAcceptance extends BmdAcceptance {
 static Object button(j producer,String id) throws Exception {
  for(Object object:producer.N()){
   if(Class.forName("com.corrodinggames.rts.game.units.a.s").getMethod("i").invoke(object)==com.corrodinggames.rts.game.units.custom.l.n(id))return object;
  }
  throw new AssertionError("Missing production button "+producer.x.i()+" -> "+id);
 }
 static void iskanderMenu(j factory,boolean russian) throws Exception {
  int count=0;
  for(Object object:factory.N()){
   Object target=Class.forName("com.corrodinggames.rts.game.units.a.s").getMethod("i").invoke(object);
   if(target instanceof com.corrodinggames.rts.game.units.custom.l){
    String id=((com.corrodinggames.rts.game.units.custom.l)target).i().toLowerCase(Locale.ROOT);
    if(id.equals("9k720")||id.equals("9k72030dep")||id.matches("ars_.*_9k720(?:30dep)?"))count++;
   }
  }
  check(russian ? count==1 : count==0,"iskander_russia_only_"+factory.x.i());
 }
 static void remove(j u){u.ci();l.B().cc.a(u);}
 static void fund(j u){
  u.bX.o=100000000;
  for(String resource:new String[]{"oil","power","supplies","fuel","uranium"})u.x.j(resource).a(u,100000000);
 }
 static void queue(j producer,String id) throws Exception {
  Object a=button(producer,id);fund(producer);
  j.class.getMethod("a",Class.forName("com.corrodinggames.rts.game.units.a.s"),boolean.class).invoke(producer,a,false);
  frame(producer);
  if(producer.dw()==null)throw new AssertionError("Production queue rejected "+id);
  boolean made=false;
  for(int i=0;i<20000 && producer.dw()!=null;i++)frame(producer);
  for(Object obj:com.corrodinggames.rts.game.units.am.bE.toArray()){
   if(obj instanceof j){j u=(j)obj;if(u.x==com.corrodinggames.rts.game.units.custom.l.n(id)&&!u.bV&&!u.ej){made=true;remove(u);}}
  }
  if(!made)throw new AssertionError("Production did not finish "+id);
 }
 static j construct(j builder,String id){
  fund(builder);builder.eo=600;builder.ep=540;builder.h(-90.0f);
  builder.ao().a(600,500,com.corrodinggames.rts.game.units.custom.l.n(id),1);
  j result=null;
  for(int tick=0;tick<20000;tick++){
   // Keep the fixture within native nanoRange. Global pathfinding/collision
   // updates are outside this controlled per-unit construction test.
   if(result!=null){builder.eo=result.eo;builder.ep=result.ep+builder.u(result)-2;}
   frame(builder);
   if(result==null)for(Object obj:com.corrodinggames.rts.game.units.am.bE.toArray()){
    if(obj instanceof j){j u=(j)obj;if(u.x==com.corrodinggames.rts.game.units.custom.l.n(id)&&!u.bV&&!u.ej){result=u;break;}}
   }
   if(result!=null){frame(result);if(bool(result,"self.completed"))return result;}
  }
  throw new AssertionError("Builder did not complete radar "+id+" progress="+(result==null?"none":result.cm));
 }
 static void runArsenal(){try{
  ScriptEngine.getInstance().getRoot().startNew("maps/skirmish/[p2]Big Island (2p).tmx");
  int variants=0,buttons=0,queued=0,guards=0;
  for(String line:Files.readAllLines(Paths.get("engine-variants.tsv"))){
   String[] r=line.split("\t");
   com.corrodinggames.rts.game.units.custom.l type=com.corrodinggames.rts.game.units.custom.l.n(r[0]);
   com.corrodinggames.rts.game.units.custom.l source=com.corrodinggames.rts.game.units.custom.l.n(r[1]);
   if(type==null||source==null)throw new AssertionError("Missing loaded variant "+r[0]);
   for(java.lang.reflect.Field field:com.corrodinggames.rts.game.units.custom.as.class.getFields()){
    if(!java.lang.reflect.Modifier.isStatic(field.getModifiers()) && !Objects.equals(field.get(type.cL),field.get(source.cL)))
     throw new AssertionError("Runtime stat changed "+r[0]+" "+field.getName());
   }
   variants++;
   if(!r[2].equals("-"))for(String p:r[2].split(",")){
    j producer=make(p,1100,1100,0);button(producer,r[0]);buttons++;
    if(r[4].equals("guard")){
     fund(producer);
     java.lang.reflect.Method available=Class.forName("com.corrodinggames.rts.game.units.a.s").getMethod("a",com.corrodinggames.rts.game.units.am.class,boolean.class);
     j own=make(r[3],1400,1400,0);
     check((Boolean)available.invoke(button(producer,r[0]),producer,false),"national_button_enabled_"+r[0]);remove(own);
     check(!(Boolean)available.invoke(button(producer,r[0]),producer,false),"foreign_button_locked_"+r[0]);guards++;
    }
    // Sample every ordinary Factory addition through its native queue. Other
    // production buttons are resolved by the native loader above.
    if(p.toLowerCase().endsWith("_factory")){queue(producer,r[0]);queued++;}
    remove(producer);
   }
  }
  System.out.println("CHECK variants_loaded_and_runtime_stats="+variants+" buttons="+buttons+" factory_queue_completions="+queued+" nationalGuards="+guards);
  j venezuelaFactory=make("VN_ModernFactory",1100,1100,0);
  iskanderMenu(venezuelaFactory,false);remove(venezuelaFactory);
  for(String line:Files.readAllLines(Paths.get("engine-defenses.tsv"))){
   String[] r=line.split("\t");
   // Reset native building footprints and pathing between independent nations.
   ScriptEngine.getInstance().getRoot().startNew("maps/skirmish/[p2]Big Island (2p).tmx");
   j hq=make(r[1],1100,1100,0),factory=make(r[2],1000,1000,0),builder=make(r[4],1000,900,0);
   iskanderMenu(factory,r[0].equals("RU"));
   hq.x.j("power").a(hq,10000);hq.bX.o=100000000;
   button(builder,r[3]);
   j radar=construct(builder,r[3]);check(bool(radar,"self.completed"),"radar_built_"+r[0]);
   action(radar,"bmdRadarInitialize");l.B().cc.a(radar);
   int totalHits=0;
   for(int tier=0;tier<3;tier++){
    queue(factory,r[5+tier]);queued++;
    j u=make(r[5+tier],500,500,0);action(u,"bmdInitialize");
    u.bz=l.B().by-4000;u.x.j("bmdAmmo").a(u,(tier+2)*2-1);float hp=u.cu;
    action(u,"bmdDeploy");
    check(u.bI(),"deploy_"+r[0]+"_tier_"+(tier+1));
    String deployed=u.x.i();
    check(!r[5+tier].startsWith("ars_") || deployed.toLowerCase().startsWith("ars_"+r[0].toLowerCase()+"_"),"national_deployed_state_"+r[0]);
    settle(u);check(bool(u,"memory.bmdAssisted")&&Math.abs(u.m()-600)<.1,"radar_support_"+r[0]);
    int capacity=(tier+2)*2,hits=0;
    for(String siloID:new String[]{"nukeLauncherWest","nukeLauncherEast"}){
     j silo=make(siloID,850,500,1);int siloHits=0;
     for(int shot=0;shot<12;shot++){
      armed(u,capacity);f real=silo.a(null,500,500,silo.x.e("siloTop").e,null,0);
      real.eo=850;real.ep=500;real.eq=20;siloHits+=attemptExisting(u,real,true);
     }
     check(siloHits>0,"real_nuke_interception_"+r[0]+"_tier_"+(tier+1)+"_"+siloID);hits+=siloHits;remove(silo);
    }
    clearShots();u.x.j("bmdAmmo").a(u,capacity-1);float before=num(u,"self.resource(type='bmdAmmo')");
    action(u,"bmdUndeploy");check(u.x==com.corrodinggames.rts.game.units.custom.l.n(r[5+tier])&&!u.bI()&&u.cu==hp&&num(u,"self.resource(type='bmdAmmo')")==before,"undeploy_state_"+r[0]);
    action(u,"modDispose");check(u.bV||u.ej,"dispose_mobile_"+r[0]);
    totalHits+=hits;
   }
   remove(radar);remove(builder);remove(factory);remove(hq);
   System.out.println("NATIONAL PASS "+r[0]+" tiers=3 realNuclearShots=72 hits="+totalHits+" radar="+r[3]);
  }
  System.out.println("ARSENAL COMPLETE variants="+variants+" buttons="+buttons+" queueCompletions="+queued+" nations=23 nuclearShots=1656");System.exit(0);
 }catch(Throwable failure){failure.printStackTrace();System.exit(3);}}
 public static void main(String[] args){l.aW=true;new Thread(()->{try{for(int i=0;i<180;i++){Thread.sleep(1000);if(com.corrodinggames.rts.game.units.custom.l.n("ars_JPN_bmdPatriotPAC3")!=null&&ScriptEngine.getInstance()!=null){ScriptEngine.getInstance().addRunnableToQueue(()->runArsenal());return;}}System.exit(2);}catch(Throwable e){e.printStackTrace();System.exit(3);}}).start();com.corrodinggames.rts.java.Main.main(args);}
}
