package eu.air17.portion.health;
import android.app.Activity;
import android.os.Bundle;
import android.widget.*;
public final class PrivacyActivity extends Activity {
    @Override public void onCreate(Bundle b){
        super.onCreate(b);var text=new TextView(this);text.setPadding(42,72,42,48);text.setTextSize(18);
        text.setText("Порция · Доступ к питанию\n\nМост запрашивает только право записывать питание в Health Connect. Он не читает шаги, вес или чужие блюда и не отправляет данные телефона на сервер.\n\nПо кнопке он получает из твоего дневника подтверждённые записи, записывает блюда и их известные нутриенты, исправляет свои ранее записанные блюда или удаляет свои отменённые записи. Этим питанием смогут пользоваться только приложения, которым ты отдельно разрешишь чтение.\n\nКлюч хранится зашифрованным. Отключение стирает ключ, но не удаляет уже переданные блюда. Ты можешь удалить их в Health Connect и отозвать разрешение в настройках Android. Аналитики и рекламы нет.");
        var scroll=new ScrollView(this);scroll.setFitsSystemWindows(true);scroll.addView(text);setContentView(scroll);
    }
}
