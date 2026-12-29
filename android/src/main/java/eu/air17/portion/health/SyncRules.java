package eu.air17.portion.health;

import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.time.*;
import java.util.Locale;
import java.util.UUID;

/** Pure, deterministic conversions shared by the client and host-side tests. */
final class SyncRules {
    private SyncRules() {}
    static String origin(String input) {
        URI uri = URI.create(input.trim());
        String path = uri.getRawPath();
        if (!"https".equalsIgnoreCase(uri.getScheme()) || uri.getHost()==null || uri.getRawUserInfo()!=null
            || uri.getRawQuery()!=null || uri.getRawFragment()!=null || !(path.isEmpty() || "/".equals(path))
            || uri.getPort()==0 || uri.getPort()>65535) throw new IllegalArgumentException("Адрес должен быть HTTPS-доменом без пути.");
        String host=uri.getHost().toLowerCase(Locale.ROOT);
        return "https://"+host+(uri.getPort()==-1 || uri.getPort()==443 ? "" : ":"+uri.getPort());
    }
    static String recordId(String instance,String entry) {
        if(instance.isBlank()||entry.isBlank()||instance.length()>256||entry.length()>512) throw new IllegalArgumentException("Пустой или слишком длинный ID.");
        return "portion:"+UUID.nameUUIDFromBytes((instance.length()+":"+instance+entry).getBytes(StandardCharsets.UTF_8));
    }
    static ZonedDateTime time(String day,String local,String timezone) {
        ZoneId zone=ZoneId.of(timezone);
        LocalDate date=LocalDate.parse(day);
        return local==null ? date.atStartOfDay(zone) : date.atTime(LocalTime.parse(local)).atZone(zone);
    }
    static double calories(double kcal) {
        if(!Double.isFinite(kcal)||kcal<0||kcal>100000) throw new IllegalArgumentException("Неверная энергия.");
        return kcal*1000.0; // platform Energy uses small calories; the diary stores kcal.
    }
    static double grams(double g) {
        if(!Double.isFinite(g)||g<0||g>100000)throw new IllegalArgumentException("Неверная масса.");
        return g;
    }
    static int meal(String text) {
        return switch (text.trim().toLowerCase(Locale.ROOT)) {
            case "завтрак","breakfast","desayuno" -> 1;
            case "обед","lunch","almuerzo","comida" -> 2;
            case "ужин","dinner","cena" -> 3;
            case "перекус","snack","merienda" -> 4;
            default -> 0;
        };
    }
}
