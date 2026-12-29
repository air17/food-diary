package eu.air17.portion.health;
public final class RulesTest {
    public static void main(String[] args) {
        assert SyncRules.origin("HTTPS://EXAMPLE.COM:443/").equals("https://example.com");
        for (String bad : new String[]{"http://example.org","https://u@foo.org","https://a.org/path","https://a.org/?secret","https://a.org/#token","https://a.org:65536"}) {
            try {SyncRules.origin(bad);throw new AssertionError(bad);}catch(IllegalArgumentException expected){}
        }
        assert !SyncRules.recordId("ab","c").equals(SyncRules.recordId("a","bc"));
        assert SyncRules.recordId("ab","c").equals(SyncRules.recordId("ab","c"));
        assert SyncRules.calories(132.5)==132500;
        assert SyncRules.meal("Завтрак")==1 && SyncRules.meal("???")==0;
        assert SyncRules.time("2026-10-25","02:30","+01:00").toInstant().toString().equals("2026-10-25T01:30:00Z");
        assert SyncRules.time("2026-03-29","03:15","Europe/Madrid").toInstant().toString().equals("2026-03-29T01:15:00Z");
        assert SyncRules.time("2026-07-01",null,"Europe/Madrid").toInstant().toString().equals("2026-06-30T22:00:00Z");
        try {SyncRules.grams(-1);throw new AssertionError();}catch(IllegalArgumentException expected){}
        try {SyncRules.calories(Double.NaN);throw new AssertionError();}catch(IllegalArgumentException expected){}
        var batch=new ChangePage<String>(6);
        batch.add(7,"A",1,"upsert");batch.add(8,"B",1,"upsert-B");batch.add(11,"A",2,"delete");
        assert batch.finish(11,false).size()==2;
        assert batch.finish(11,false).contains("delete");
        assert !batch.finish(11,false).contains("upsert");
        batch.add(12,"A",2,"delete"); assert batch.finish(12,false).size()==2;
        try {batch.finish(13,true);throw new AssertionError();}catch(IllegalArgumentException expected){}
        try {batch.add(12,"A",1,"stale");throw new AssertionError();}catch(IllegalArgumentException expected){}
        try {batch.add(7,"B",2,"bad cursor");throw new AssertionError();}catch(IllegalArgumentException expected){}
        try {new ChangePage<>(0).finish(0,true);throw new AssertionError();}catch(IllegalArgumentException expected){}
        assert new ChangePage<>(5).finish(5,false).isEmpty();
        System.out.println("SyncRules tests passed.");
    }
}
