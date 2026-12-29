package eu.air17.portion.health;

import org.json.*;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.function.BooleanSupplier;
import javax.net.ssl.HttpsURLConnection;
import android.content.SharedPreferences;

final class DiaryClient {
    static final class SafeError extends IOException { SafeError(String m){super(m);} }
    private final String origin, token; private final HealthWriter writer; private final SharedPreferences prefs;
    DiaryClient(String origin,String token,HealthWriter writer,SharedPreferences prefs){
        this.origin=SyncRules.origin(origin);this.token=token;this.writer=writer;this.prefs=prefs;
    }
    private JSONObject page(long cursor)throws Exception{
        var url=URI.create(origin+"/api/v1/nutrition/changes?after="+cursor+"&limit=100").toURL();
        HttpsURLConnection c=(HttpsURLConnection)url.openConnection();
        c.setConnectTimeout(12000);c.setReadTimeout(20000);c.setInstanceFollowRedirects(false);c.setUseCaches(false);
        c.setRequestProperty("Accept","application/json");c.setRequestProperty("Authorization","Bearer "+token);
        try{
            int status=c.getResponseCode();
            if(status==401||status==403)throw new SafeError("Ключ не принят. Выпусти новый ключ экспорта в дневнике.");
            if(status!=200)throw new SafeError("Сервер дневника вернул HTTP "+status+". Проверь адрес и попробуй снова.");
            try(InputStream in=c.getInputStream();var out=new ByteArrayOutputStream()){
                byte[] buf=new byte[8192];int count;
                while((count=in.read(buf))!=-1) {
                    if(out.size()+count>1_048_576)throw new SafeError("Ответ сервера слишком велик.");
                    out.write(buf,0,count);
                }
                return new JSONObject(new String(out.toByteArray(),StandardCharsets.UTF_8));
            }
        }finally{c.disconnect();}
    }
    int sync(BooleanSupplier cancelled) throws Exception{
        long cursor=prefs.getLong("cursor",0);String bound=prefs.getString("instance","");
        int processed=0;
        while(!cancelled.getAsBoolean()){
            JSONObject p=page(cursor);String instance=p.getString("instance_id");
            if(instance.isBlank()||instance.length()>256)throw new SafeError("Дневник не сообщил свой идентификатор.");
            if(!bound.isEmpty()&&!bound.equals(instance))throw new SafeError("Это другой дневник. Сначала отключи прежний.");
            JSONArray a=p.getJSONArray("changes"); long next=p.getLong("next_cursor");
            if(a.length()>100)throw new SafeError("Некорректная страница событий.");
            var batch=new ChangePage<JSONObject>(cursor);
            for(int i=0;i<a.length();i++){
                JSONObject change=a.getJSONObject(i);
                batch.add(change.getLong("cursor"),change.getString("id"),change.getLong("revision"),change);
            }
            Collection<JSONObject> latest=batch.finish(next,p.getBoolean("has_more"));
            if(cancelled.getAsBoolean())break;
            writer.apply(instance,latest);
            if(!prefs.edit().putString("instance",instance).putLong("cursor",next).commit())throw new SafeError("Не удалось сохранить позицию синхронизации.");
            bound=instance;cursor=next;processed+=latest.size();
            if(!p.getBoolean("has_more")) return processed;
        }
        throw new SafeError("Синхронизация остановлена. Её можно продолжить.");
    }
}
