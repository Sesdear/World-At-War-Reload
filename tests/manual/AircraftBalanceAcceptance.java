/** RW 1.15 native-loader and controlled aircraft probes, not a played match.
 * Expectations are exported directly from the cached balance workbook. */
import java.nio.file.*;
import java.util.*;
import com.corrodinggames.rts.game.units.custom.j;
import com.corrodinggames.rts.game.units.custom.bh;
import com.corrodinggames.rts.game.units.custom.bn;
import com.corrodinggames.rts.game.f;
import com.corrodinggames.librocket.scripts.ScriptEngine;

public class AircraftBalanceAcceptance extends ArsenalAcceptance {
 static final Map<String,String[]> scalars=new HashMap<>();
 static int comparisons=0;
 static com.corrodinggames.rts.game.units.custom.l type(String id){
  com.corrodinggames.rts.game.units.custom.l result=com.corrodinggames.rts.game.units.custom.l.n(id);
  if(result==null)throw new AssertionError("Aircraft not loaded: "+id);return result;
 }
 static void near(double actual,String expected,String label){
  if(expected.equals("-"))return;
  double wanted=Double.parseDouble(expected), tolerance=Math.max(.00001,Math.abs(wanted)*.000002);
  if(!Double.isFinite(actual)||Math.abs(actual-wanted)>tolerance)
   throw new AssertionError(label+" expected="+wanted+" actual="+actual);
  comparisons++;
 }
 static void exact(int actual,String expected,String label){
  if(expected.equals("-"))return;
  if(actual!=Double.parseDouble(expected))throw new AssertionError(label+" expected="+expected+" actual="+actual);
  comparisons++;
 }
 static void stats(com.corrodinggames.rts.game.units.custom.l t,String[] r){
  exact(t.cL.c,r[1],r[0]+" HP");
  near(t.cL.j/t.aG,r[2],r[0]+" speed");
  near(t.cL.k,r[3],r[0]+" turn");
  near(t.dN/t.aG,r[4],r[0]+" acceleration");
  near(t.cL.d,r[5],r[0]+" energy");
  near(t.cP,r[6],r[0]+" energyRegen");
  near(t.cL.i/t.aG,r[7],r[0]+" attackRange");
  exact(t.cL.n,r[8],r[0]+" sight");
  exact(t.eM,r[9],r[0]+" transportCapacity");
 }
 static void liveStats(j u){
  String[] r=scalars.get(u.x.i().toLowerCase(Locale.ROOT));
  if(r==null)throw new AssertionError("Conversion outside aircraft balance: "+u.x.i());
  exact(u.y.c,r[1],u.x.i()+" converted HP");
  near(u.y.j/u.x.aG,r[2],u.x.i()+" converted speed");
  near(u.y.k,r[3],u.x.i()+" converted turn");
  near(u.y.d,r[5],u.x.i()+" converted energy");
  near(u.y.i/u.x.aG,r[7],u.x.i()+" converted range");
 }
 static String tags(com.corrodinggames.rts.game.units.custom.h tags){
  if(tags==null)return "-";
  TreeSet<String> names=new TreeSet<>();
  for(com.corrodinggames.rts.game.units.custom.g tag:tags.a)names.add(tag.toString().toLowerCase(Locale.ROOT));
  return names.isEmpty()?"-":String.join(",",names);
 }
 static void mutator(String[] r){
  bh p=type(r[0]).f(r[1]);
  if(p==null)throw new AssertionError("Missing projectile for mutator: "+r[0]+" "+r[1]);
  Set<Object> found=Collections.newSetFromMap(new IdentityHashMap<Object,Boolean>());
  if(p.be!=null)found.addAll(Arrays.asList(p.be.toArray()));
  if(p.bf!=null)found.addAll(Arrays.asList(p.bf.toArray()));
  for(Object item:found){
   com.corrodinggames.rts.game.h m=(com.corrodinggames.rts.game.h)item;
   if(tags(m.a).equals(r[2])&&tags(m.b).equals(r[3])){
    near(m.c,r[4],r[0]+" "+r[1]+" direct target mutator");
    near(m.d,r[5],r[0]+" "+r[1]+" area target mutator");return;
   }
  }
  throw new AssertionError("Missing target mutator "+Arrays.toString(r));
 }
 static void nativeAction(j u,String id){
  if(u.x.h(id)==null)throw new AssertionError("Missing aircraft action "+u.x.i()+" "+id);
  action(u,id);
 }
 static float resource(j u,String name){return num(u,"self.resource(type='"+name+"')");}
 static void setResource(j u,String name,double amount){u.x.j(name).a(u,amount);}
 static void attach(j parent,j child){
  check(parent.a(child,parent.x.i("1")),"aircraft_attach_"+parent.x.i());
  check(bool(child,"self.hasParent()"),"aircraft_parent_visible_"+child.x.i());
 }
 static void services() throws Exception {
  // Actions are executed through RW's native action implementation after the
  // parent/ground predicates are established; this is not an approach/landing AI test.
  j airfield=make("US_airstrip",900,900,0),plane=make("f16US",900,900,0);
  String[] service=Files.readAllLines(Paths.get("aircraft-balance-service.tsv")).get(0).split("\t",-1);
  double fuel=Double.parseDouble(service[1]),refill=Double.parseDouble(service[2]),flares=Double.parseDouble(service[3]);
  // Explicit native creation actions isolate the amount from any first-frame
  // consumption/reload and also check that the event actions remain loadable.
  setResource(plane,"localfuel",0);nativeAction(plane,"fuelcreated");
  near(resource(plane,"localfuel"),service[1],"aircraft_native_fuel_creation");
  setResource(plane,"localflares",0);nativeAction(plane,"createdflares");
  near(resource(plane,"localflares"),service[3],"aircraft_native_flare_creation");
  attach(airfield,plane);plane.eq=0;
  check(!bool(plane,"self.isFlying()"),"aircraft_airfield_grounded");
  setResource(plane,"localfuel",fuel/2);nativeAction(plane,"refuelairstrip");
  near(resource(plane,"localfuel"),Double.toString(fuel/2+refill),"aircraft_airfield_refill_above_old_capacity");
  setResource(plane,"localfuel",fuel);nativeAction(plane,"refuelairstrip");
  near(resource(plane,"localfuel"),service[1],"aircraft_airfield_full_guard");
  setResource(plane,"localflares",flares/2);nativeAction(plane,"reloadflare");
  near(resource(plane,"localflares"),Double.toString(flares/2+1),"aircraft_flare_refill_above_old_capacity");
  setResource(plane,"localflares",flares);nativeAction(plane,"reloadflare");
  near(resource(plane,"localflares"),service[3],"aircraft_flare_full_guard");
  // The actual payload conversion must retain the rebalanced instance stats.
  nativeAction(plane,"airToair");
  check(plane.x==type("f16AirToAirUS"),"aircraft_payload_conversion");liveStats(plane);
  near(resource(plane,"localfuel"),service[1],"aircraft_conversion_retains_fuel");
  near(resource(plane,"localflares"),service[3],"aircraft_conversion_retains_flares");
  airfield.b(plane);remove(plane);remove(airfield);

  String[] nearService=Files.readAllLines(Paths.get("aircraft-balance-service.tsv")).get(1).split("\t",-1);
  j tanker=make("kc130JPN",1000,1000,0),attacker=make(nearService[0],1000,1000,0);
  attach(tanker,attacker);
  check(bool(attacker,"self.hasParent(withTag='gastankerair')"),"aircraft_tanker_parent_tag");
  double tankFuel=Double.parseDouble(nearService[1]),tankRefill=Double.parseDouble(nearService[2]);
  setResource(attacker,"localfuel",tankFuel/2);nativeAction(attacker,"refueltankernear");
  near(resource(attacker,"localfuel"),Double.toString(tankFuel/2+tankRefill),"aircraft_tanker_refill_above_old_capacity");
  setResource(attacker,"localfuel",tankFuel);nativeAction(attacker,"refueltankernear");
  near(resource(attacker,"localfuel"),nearService[1],"aircraft_tanker_full_guard");
  nativeAction(attacker,"tankerdisconnect");
  check(!bool(attacker,"self.hasParent()"),"aircraft_tanker_disconnect");remove(attacker);remove(tanker);

  j parked=make("y_20landed",1200,1200,0);parked.eq=0;liveStats(parked);
  check(parked.x.cL.j<type("y_20").cL.j&&parked.x.cL.k==0&&parked.x.dN==0,"aircraft_parked_differences");
  nativeAction(parked,"land");check(parked.x==type("y_20"),"aircraft_parked_takeoff_conversion");liveStats(parked);remove(parked);
 }
 static void runAircraftBalance(){try{
  ScriptEngine.getInstance().getRoot().startNew("maps/skirmish/[p2]Big Island (2p).tmx");
  for(String line:Files.readAllLines(Paths.get("aircraft-balance-scalars.tsv"))){
   String[] r=line.split("\t",-1);scalars.put(r[0].toLowerCase(Locale.ROOT),r);stats(type(r[0]),r);
  }
  check(scalars.size()==538,"aircraft_all_538_scalar_configurations");
  int slots=0,terminal=0,mutators=0,ew=0;
  Set<String> terminalTypes=new HashSet<>();
  for(String line:Files.readAllLines(Paths.get("aircraft-balance-weapons.tsv"))){
   String[] r=line.split("\t",-1);com.corrodinggames.rts.game.units.custom.l t=type(r[0]);
   bn turret=t.e(r[1]);bh definition=t.f(r[2]);
   if(turret==null||definition==null)throw new AssertionError("Missing weapon "+Arrays.toString(r));
   if(turret.R!=definition.bi)throw new AssertionError("Wrong projectile binding "+r[0]+" "+r[1]);
   near(turret.ab/t.aG,r[6],r[0]+" "+r[1]+" limitingRange");
   j shooter=make(r[0],600,600,0);
   if(!r[7].equals("-")){
    // Invoke the launch projectile's native spawnUnit definition and fire its
    // resulting terminal service unit, proving both links rather than testing
    // the harmless aircraft launch projectile as if it were impact damage.
    if(definition.aZ==null)throw new AssertionError("Missing Harpoon spawnUnit "+r[0]);
    com.corrodinggames.rts.gameFramework.utility.m spawned=new com.corrodinggames.rts.gameFramework.utility.m();
    definition.aZ.a(spawned,shooter.bX,shooter,false);
    if(spawned.size()!=1||!(((Object)spawned.get(0)) instanceof j))throw new AssertionError("Harpoon spawn count "+r[0]);
    j missile=(j)spawned.get(0);
    check(missile.x==type(r[7]),"aircraft_harpoon_terminal_binding_"+r[0]+"_"+r[1]);
    remove(shooter);shooter=missile;t=missile.x;turret=t.e("tomahawk");definition=t.f("harpoondamage");
    terminalTypes.add(r[7]);terminal++;
   }
   exact(definition.b,r[8],r[0]+" "+r[1]+" integer direct base");
   exact(definition.c,r[9],r[0]+" "+r[1]+" integer area base");
   near(t.cL.f,r[10],r[0]+" "+r[1]+" shootDamageMultiplier");
   near(definition.aR,r[11],r[0]+" buildingDamageMultiplier");
   near(definition.aS,r[12],r[0]+" shieldDamageMultiplier");
   near(definition.aV,r[13],r[0]+" armourIgnoreAmount");
   f shot=shooter.a(null,700,600,turret.e,definition,0);
   near(shot.U,r[3],r[0]+" "+r[1]+" native direct damage");
   near(shot.Y,r[4],r[0]+" "+r[1]+" native area damage");
   near(shot.Z,r[5],r[0]+" "+r[1]+" native area radius");
   shot.a();remove(shooter);slots++;
  }
  check(terminalTypes.size()==2,"aircraft_harpoon_two_terminal_configurations");
  for(String line:Files.readAllLines(Paths.get("aircraft-balance-mutators.tsv"))){mutator(line.split("\t",-1));mutators++;}
  for(String line:Files.readAllLines(Paths.get("aircraft-balance-ew.tsv"))){
   String[] r=line.split("\t",-1);near(type(r[0]).e(r[1]).am,r[2],r[0]+" "+r[1]+" EW distance");ew++;
  }
  services();clearShots();
  System.out.println("AIRCRAFT BALANCE COMPLETE configurations="+scalars.size()+" slots="+slots+" harpoonChains="+terminal+" harpoonTypes="+terminalTypes.size()+" targetMutators="+mutators+" ewTurrets="+ew+" numericComparisons="+comparisons+" controlledServices=true conversions=true");
  System.exit(0);
 }catch(Throwable failure){failure.printStackTrace();System.exit(3);}}
 public static void main(String[] args){
  com.corrodinggames.rts.gameFramework.l.aW=true;
  new Thread(()->{try{
   for(int i=0;i<180;i++){Thread.sleep(1000);
    if(com.corrodinggames.rts.game.units.custom.l.n("f16US")!=null&&ScriptEngine.getInstance()!=null){
     ScriptEngine.getInstance().addRunnableToQueue(()->runAircraftBalance());return;}
   }System.exit(2);
  }catch(Throwable failure){failure.printStackTrace();System.exit(3);}}).start();
  try{com.corrodinggames.rts.java.Main.main(args);}
  catch(Throwable failure){failure.printStackTrace();System.exit(3);}
 }
}
