package eu.air17.portion.health;

import android.app.*;
import android.content.*;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.health.connect.HealthConnectManager;
import android.os.*;
import android.text.InputType;
import android.view.*;
import android.widget.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicBoolean;

public final class MainActivity extends Activity {
    private static final String PERMISSION="android.permission.health.WRITE_NUTRITION";
    private SharedPreferences prefs;
    private EditText server,key; private TextView status; private CheckBox consent; private Button sync,forget;
    private final ExecutorService worker=Executors.newSingleThreadExecutor();
    private final AtomicBoolean stopped=new AtomicBoolean();
    private static final AtomicBoolean running=new AtomicBoolean();
    private int dp(int n){return Math.round(getResources().getDisplayMetrics().density*n);}
    private GradientDrawable shape(int color,int radius){var d=new GradientDrawable();d.setColor(color);d.setCornerRadius(dp(radius));return d;}
    private TextView label(String value,int sp,int color){var t=new TextView(this);t.setText(value);t.setTextSize(sp);t.setTextColor(color);return t;}
    private Button btn(String value){var b=new Button(this);b.setText(value);b.setAllCaps(false);b.setMinHeight(dp(48));return b;}
    private void add(LinearLayout layout,View v,int margin){
        var lp=new LinearLayout.LayoutParams(-1,-2);lp.topMargin=dp(margin);layout.addView(v,lp);
    }
    @Override public void onCreate(Bundle state){
        super.onCreate(state);prefs=getSharedPreferences("private-connection",MODE_PRIVATE);
        var scroll=new ScrollView(this);scroll.setBackgroundColor(0xfff2f5ee);scroll.setFillViewport(true);
        var form=new LinearLayout(this);form.setOrientation(LinearLayout.VERTICAL);form.setPadding(dp(20),dp(26),dp(20),dp(28));
        scroll.setOnApplyWindowInsetsListener((v,in)->{var s=in.getInsets(WindowInsets.Type.systemBars()|WindowInsets.Type.displayCutout());v.setPadding(s.left,s.top,s.right,s.bottom);return in;});
        scroll.addView(form);setContentView(scroll);
        var brand=label("ПОРЦИЯ   /   ПОДКЛЮЧЕНИЯ",13,0xff356145);brand.setLetterSpacing(.10f);add(form,brand,0);
        var head=label("Питание на телефоне",31,0xff18271f);head.setTypeface(Typeface.DEFAULT,Typeface.BOLD);add(form,head,12);
        add(form,label("Из личного дневника в Health Connect. Разреши Samsung Health или Google Health читать питание, чтобы увидеть его там.",16,0xff425447),6);
        var card=new LinearLayout(this);card.setOrientation(LinearLayout.VERTICAL);card.setPadding(dp(16),dp(16),dp(16),dp(16));card.setBackground(shape(Color.WHITE,18));add(form,card,22);
        add(card,label("Сервер дневника",14,0xff304639),0);server=new EditText(this);server.setSingleLine(true);server.setHint("https://дневник.example");server.setInputType(InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_VARIATION_URI);server.setText(prefs.getString("origin",""));add(card,server,2);
        add(card,label("Ключ экспорта · из настроек дневника",14,0xff304639),12);key=new EditText(this);key.setSingleLine(true);
        key.setInputType(InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_VARIATION_PASSWORD);key.setSaveEnabled(false);key.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO);
        key.setHint(prefs.contains("sealed")?"Сохранён на этом телефоне":"Вставь ключ");add(card,key,2);
        consent=new CheckBox(this);consent.setText("Передать подтверждённые блюда, включая историю. Если время не записано, использовать начало дня (00:00) с пометкой. Оценочные значения передаются со знаком ≈ в названии.");
        consent.setChecked(prefs.getBoolean("consent",false));add(card,consent,9);
        sync=btn("Синхронизировать питание");sync.setTextColor(Color.WHITE);sync.setBackground(shape(0xff345d4d,12));sync.setOnClickListener(v->begin());add(card,sync,12);
        status=label("Часы и датчики не используются. Синхронизация запускается только по кнопке.",14,0xff526256);status.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);add(card,status,12);
        forget=btn("Забыть подключение");forget.setOnClickListener(v->new AlertDialog.Builder(this).setTitle("Отключить дневник?")
            .setMessage("Сохранённый ключ и позиция синхронизации будут стёрты. Ранее переданные блюда останутся в Health Connect.")
            .setNegativeButton("Отмена",null).setPositiveButton("Отключить",(d,w)->{
                if(running.get()){status.setText("Дождись завершения синхронизации.");return;}
                try {Credentials.clear();if(!prefs.edit().clear().commit())throw new Exception();server.setText("");key.setText("");key.setHint("Вставь ключ");consent.setChecked(false);status.setText("Подключение удалено.");}catch(Exception e){status.setText("Не удалось очистить подключение.");}
            }).show());add(form,forget,8);
        var permissions=btn("Разрешения Health Connect");permissions.setOnClickListener(v->{
            try{startActivity(new Intent(HealthConnectManager.ACTION_MANAGE_HEALTH_PERMISSIONS).putExtra(Intent.EXTRA_PACKAGE_NAME,getPackageName()));}
            catch(ActivityNotFoundException e){status.setText("Открой настройки Android и найди Health Connect.");}
        });add(form,permissions,4);
        var privacy=btn("Как используются данные");privacy.setOnClickListener(v->startActivity(new Intent(this,PrivacyActivity.class)));add(form,privacy,4);
    }
    private void begin(){
        if(!consent.isChecked()){status.setText("Подтверди, какие данные нужно передать.");return;}
        if(getSystemService(HealthConnectManager.class)==null){status.setText("Служба Health Connect недоступна на этом устройстве.");return;}
        if(checkSelfPermission(PERMISSION)!=PackageManager.PERMISSION_GRANTED){requestPermissions(new String[]{PERMISSION},7);return;}
        String origin;
        try{origin=SyncRules.origin(server.getText().toString());}catch(Exception e){status.setText("Укажи HTTPS-адрес сервера без пути.");return;}
        String entered=key.getText().toString().trim();String savedOrigin=prefs.getString("origin","");
        if(!savedOrigin.isEmpty()&&!origin.equals(savedOrigin)){status.setText("Для смены сервера сначала нажми «Забыть подключение».");return;}
        if(entered.isEmpty()&&!prefs.contains("sealed")){status.setText("Вставь ключ экспорта из настроек дневника.");return;}
        if(!running.compareAndSet(false,true)){status.setText("Дождись завершения предыдущей синхронизации.");return;}
        sync.setEnabled(false);forget.setEnabled(false);status.setText("Синхронизирую питание…");key.setText("");
        worker.execute(()->{
            String result;
            try{
                String tok=entered.isEmpty()?Credentials.open(origin,prefs.getString("sealed","")):entered;
                if(tok.isBlank()||tok.length()>1024||!tok.matches("[!-~]+"))throw new DiaryClient.SafeError("Некорректный ключ. Вставь его целиком.");
                var edit=prefs.edit().putString("origin",origin).putBoolean("consent",true);
                if(!entered.isEmpty())edit.putString("sealed",Credentials.seal(origin,tok));
                if(!edit.commit())throw new DiaryClient.SafeError("Не удалось сохранить подключение.");
                int count=new DiaryClient(origin,tok,new HealthWriter(getSystemService(HealthConnectManager.class)),prefs).sync(stopped::get);
                result=count==0?"Дневник уже синхронизирован.":"Готово. Обработано изменений: "+count+". Проверь раздел «Питание» в Health Connect.";
            }catch(DiaryClient.SafeError e){result=e.getMessage();}
            catch(java.util.concurrent.ExecutionException e){result="Health Connect не принял часть данных. Проверь разрешение на запись и повтори позже.";}
            catch(Exception e){result="Не удалось завершить синхронизацию. Проверь интернет, адрес, доступ к питанию и ключ. Завершённые страницы сохранены.";}
            finally{running.set(false);}
            final String message=result;runOnUiThread(()->{if(!isDestroyed()){status.setText(message);sync.setEnabled(true);forget.setEnabled(true);key.setHint(prefs.contains("sealed")?"Сохранён на этом телефоне":"Вставь ключ");}});
        });
    }
    @Override public void onRequestPermissionsResult(int code,String[] permissions,int[] grants){
        super.onRequestPermissionsResult(code,permissions,grants);
        if(code==7){if(checkSelfPermission(PERMISSION)==PackageManager.PERMISSION_GRANTED) begin(); else status.setText("Доступ не выдан. Разреши приложению «Порция» записывать питание в настройках Health Connect.");}
    }
    @Override public void onDestroy(){stopped.set(true);worker.shutdown();super.onDestroy();}
}
