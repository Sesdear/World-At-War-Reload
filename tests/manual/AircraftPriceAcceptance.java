/** Native loader, menu prices, queue debits/refunds and mode costs. */
import java.nio.file.*;
import java.util.*;
import com.corrodinggames.rts.game.units.custom.j;
import com.corrodinggames.rts.game.units.custom.d.b;
import com.corrodinggames.librocket.scripts.ScriptEngine;

public class AircraftPriceAcceptance extends ArsenalAcceptance {
 static double oil(b cost,com.corrodinggames.rts.game.units.custom.l type){
  return cost.k.a(type.j("oil"));
 }
 static void price(b cost,com.corrodinggames.rts.game.units.custom.l type,int money,int oil,String label){
  if(cost.b!=money||Math.abs(oil(cost,type)-oil)>.01)
   throw new AssertionError(label+" expected="+money+","+oil+" actual="+cost.b+","+oil(cost,type));
 }
 static void runAircraft(){try{
  ScriptEngine.getInstance().getRoot().startNew("maps/skirmish/[p2]Big Island (2p).tmx");
  // Satisfy the existing aircraft technology prerequisite in the test scene.
  j operations=make("opsUS",1400,1400,0);
  Map<String,int[]> expected=new HashMap<>();
  int configurations=0,menus=0,modes=0;
  for(String line:Files.readAllLines(Paths.get("aircraft-prices.tsv"))){
   String[] r=line.split("\t");
   com.corrodinggames.rts.game.units.custom.l type=com.corrodinggames.rts.game.units.custom.l.n(r[0]);
   if(type==null)throw new AssertionError("Aircraft not loaded "+r[0]);
   int money=Integer.parseInt(r[1]),oil=Integer.parseInt(r[2]);
   price(type.u(),type,money,oil,r[0]);expected.put(r[0].toLowerCase(Locale.ROOT),new int[]{money,oil});configurations++;
  }
  for(String line:Files.readAllLines(Paths.get("aircraft-menus.tsv"))){
   String[] r=line.split("\t");j producer=make(r[0],1100,1100,0);
   Class<?> actionType=Class.forName("com.corrodinggames.rts.game.units.a.s");
   Object a=button(producer,r[1]);int[] wanted=expected.get(r[1].toLowerCase(Locale.ROOT));
   price((b)actionType.getMethod("B").invoke(a),producer.x,wanted[0],wanted[1],r[0]+" -> "+r[1]);
   b streaming=(b)actionType.getMethod("r_").invoke(a);
   if(streaming!=null)price(streaming,producer.x,0,0,"unexpected streaming charge");
   fund(producer);double beforeMoney=producer.bX.o,beforeOil=producer.x.j("oil").a(producer);
   j.class.getMethod("a",actionType,boolean.class).invoke(producer,a,false);
   frame(producer);
   if(producer.dw()==null)throw new AssertionError("Queue rejected "+r[0]+" -> "+r[1]);
   if(Math.abs(beforeMoney-producer.bX.o-wanted[0])>.01 ||
      Math.abs(beforeOil-producer.x.j("oil").a(producer)-wanted[1])>.01)
    throw new AssertionError("Incorrect production debit "+r[0]+" -> "+r[1]);
   j.class.getMethod("a",actionType,boolean.class).invoke(producer,a,true);
   if(Math.abs(beforeMoney-producer.bX.o)>.01 || Math.abs(beforeOil-producer.x.j("oil").a(producer))>.01)
    throw new AssertionError("Incorrect cancellation refund "+r[0]+" -> "+r[1]);
   remove(producer);menus++;
  }
  for(String line:Files.readAllLines(Paths.get("aircraft-modes.tsv"))){
   String[] r=line.split("\t");
   com.corrodinggames.rts.game.units.custom.l type=com.corrodinggames.rts.game.units.custom.l.n(r[0]);
   Object a=type.h(r[1]);if(a==null)throw new AssertionError("Missing mode action "+r[0]+" "+r[1]);
   b cost=(b)Class.forName("com.corrodinggames.rts.game.units.a.s").getMethod("B").invoke(a);
   price(cost,type,Integer.parseInt(r[2]),Integer.parseInt(r[3]),r[0]+" mode "+r[1]);modes++;
  }
  j plane=make("f16US",900,900,0);fund(plane);double money=plane.bX.o,oil=plane.x.j("oil").a(plane);
  action(plane,"airToair");
  check(plane.x==com.corrodinggames.rts.game.units.custom.l.n("f16AirToAirUS"),"aircraft_payload_conversion");
  check(plane.bX.o==money&&plane.x.j("oil").a(plane)==oil,"payload_no_purchase_charge_or_refund");remove(plane);
  System.out.println("AIRCRAFT COMPLETE configurations="+configurations+" menus="+menus+" debits="+menus+" refunds="+menus+" modePrices="+modes);
  System.exit(0);
 }catch(Throwable failure){failure.printStackTrace();System.exit(3);}}
 public static void main(String[] args){
  com.corrodinggames.rts.gameFramework.l.aW=true;
  new Thread(()->{try{
   for(int i=0;i<180;i++){Thread.sleep(1000);
    if(com.corrodinggames.rts.game.units.custom.l.n("f16US")!=null&&ScriptEngine.getInstance()!=null){
     ScriptEngine.getInstance().addRunnableToQueue(()->runAircraft());return;}
   }System.exit(2);
  }catch(Throwable e){e.printStackTrace();System.exit(3);}}).start();
  com.corrodinggames.rts.java.Main.main(args);
 }
}
