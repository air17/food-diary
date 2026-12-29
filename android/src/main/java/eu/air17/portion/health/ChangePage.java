package eu.air17.portion.health;

import java.util.*;

/** A validated feed page never advances past a failed batch; compact intermediate edits per row. */
final class ChangePage<T> {
    private final Map<String,T> latest = new LinkedHashMap<>();
    private final Map<String,Long> revisions = new HashMap<>();
    private long position;
    ChangePage(long after) { if(after<0) throw new IllegalArgumentException("Invalid cursor");position=after; }
    void add(long pos,String id,long revision,T value) {
        if(id==null||id.isEmpty()||pos<=position||revision<=0||revision<revisions.getOrDefault(id,0L))
            throw new IllegalArgumentException("Invalid change order");
        // The feed may repeat the same current revision for several historical audit cursors.
        position=pos;latest.put(id,value);revisions.put(id,revision);
    }
    Collection<T> finish(long next,boolean hasMore) {
        if(next!=position || (latest.isEmpty()&&hasMore))throw new IllegalArgumentException("Invalid next cursor");
        return Collections.unmodifiableCollection(latest.values());
    }
}
