package eu.air17.portion.health;

import android.health.connect.*;
import android.health.connect.datatypes.*;
import android.health.connect.datatypes.Record;
import android.health.connect.datatypes.units.*;
import android.os.OutcomeReceiver;
import org.json.*;
import java.time.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.function.Consumer;

final class HealthWriter {
    private final HealthConnectManager manager;
    HealthWriter(HealthConnectManager manager){this.manager=Objects.requireNonNull(manager);}
    private static Mass mass(JSONObject values,String key) throws JSONException {
        return Mass.fromGrams(SyncRules.grams(values.getDouble(key)));
    }
    private static String label(JSONObject c,String time) throws JSONException {
        String name=c.getString("name");
        JSONArray estimates=c.optJSONArray("estimated");
        if(estimates!=null && estimates.length()>0)name+=" · ≈ состав";
        return time==null ? name+" · время не указано" : name;
    }
    static NutritionRecord record(String instance,JSONObject c) throws Exception {
        String time=c.isNull("local_time") ? null : c.getString("local_time");
        ZonedDateTime zt=SyncRules.time(c.getString("day"),time,c.getString("timezone"));
        Instant start=zt.toInstant();
        long revision=c.getLong("revision");
        if(revision<=0)throw new IllegalArgumentException("Invalid revision");
        Metadata metadata=new Metadata.Builder().setRecordingMethod(Metadata.RECORDING_METHOD_MANUAL_ENTRY)
            .setClientRecordId(SyncRules.recordId(instance,c.getString("id"))).setClientRecordVersion(revision).build();
        var b=new NutritionRecord.Builder(metadata,start,start.plusMillis(1))
            .setStartZoneOffset(zt.getOffset()).setEndZoneOffset(zt.getOffset())
            .setMealType(SyncRules.meal(c.optString("meal",""))).setMealName(label(c,time));
        var n=c.getJSONObject("nutrients");
        if(!n.isNull("kcal")) b.setEnergy(Energy.fromCalories(SyncRules.calories(n.getDouble("kcal"))));
        if(!n.isNull("protein")) b.setProtein(mass(n,"protein"));
        if(!n.isNull("fat")) b.setTotalFat(mass(n,"fat"));
        if(!n.isNull("carbs")) b.setTotalCarbohydrate(mass(n,"carbs"));
        if(!n.isNull("sat_fat")) b.setSaturatedFat(mass(n,"sat_fat"));
        if(!n.isNull("fiber")) b.setDietaryFiber(mass(n,"fiber"));
        if(!n.isNull("sugar")) b.setSugar(mass(n,"sugar"));
        // HC has sodium, NOT table salt. Never silently substitute one for the other.
        return b.build();
    }
    private static <T> void await(Consumer<OutcomeReceiver<T,HealthConnectException>> action) throws Exception{
        var future=new CompletableFuture<T>();
        action.accept(new OutcomeReceiver<>() {
            @Override public void onResult(T result){future.complete(result);}
            @Override public void onError(HealthConnectException error){future.completeExceptionally(error);}
        });
        future.get(30,TimeUnit.SECONDS);
    }
    void apply(String instance,Collection<JSONObject> latest) throws Exception{
        List<Record> up=new ArrayList<>(); List<RecordIdFilter> del=new ArrayList<>();
        for(JSONObject c:latest){
            String key=SyncRules.recordId(instance,c.getString("id"));
            switch(c.getString("state")){
                case "upsert" -> up.add(record(instance,c));
                case "delete" -> del.add(RecordIdFilter.fromClientRecordId(NutritionRecord.class,key));
                default -> throw new IllegalArgumentException("Unknown change");
            }
        }
        // Only one (latest) change per item per page. Replaying a page is safe on partial failure.
        if(!up.isEmpty()) HealthWriter.<InsertRecordsResponse>await(cb->manager.insertRecords(up,Runnable::run,cb));
        if(!del.isEmpty()) HealthWriter.<Void>await(cb->manager.deleteRecords(del,Runnable::run,cb));
    }
}
