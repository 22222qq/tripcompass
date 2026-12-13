package com.tripcompass.companion;

import android.Manifest;
import android.app.Activity;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.ContentValues;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.database.Cursor;
import android.graphics.Color;
import android.net.Uri;
import android.provider.CalendarContract;
import android.view.Gravity;
import android.webkit.JavascriptInterface;
import android.widget.Toast;

import java.util.TimeZone;

/**
 * 网页与原生能力的唯一接口。
 * 约定：所有方法都不得抛异常到 JS 侧，失败时返回 false 或静默。
 * 无原生能力时网页里的 TC 对象会自动降级，所以这些方法只在 App 内被调用。
 */
public class TcBridge {

    public static final String CHANNEL_ID = "tripcompass_daily";
    private final Activity activity;

    public TcBridge(Activity activity) {
        this.activity = activity;
    }

    @JavascriptInterface
    public boolean available() {
        return true;
    }

    @JavascriptInterface
    public String serverUrl() {
        return activity.getSharedPreferences("tc_settings", Context.MODE_PRIVATE)
                .getString("server_url", MainActivity.DEFAULT_URL);
    }

    @JavascriptInterface
    public void toast(String message) {
        activity.runOnUiThread(() -> {
            Toast t = Toast.makeText(activity, message == null ? "" : message, Toast.LENGTH_SHORT);
            t.setGravity(Gravity.BOTTOM, 0, 120);
            t.show();
        });
    }

    /** 系统通知：播报页的「推送到手机」按钮调用。 */
    @JavascriptInterface
    public boolean notify(String title, String body) {
        activity.runOnUiThread(() -> {
            try {
                NotificationManager nm =
                        (NotificationManager) activity.getSystemService(Context.NOTIFICATION_SERVICE);
                NotificationChannel channel = new NotificationChannel(
                        CHANNEL_ID, "行程播报", NotificationManager.IMPORTANCE_HIGH);
                channel.setDescription("出发前后的行程提醒");
                nm.createNotificationChannel(channel);

                Intent open = new Intent(activity, MainActivity.class);
                int flags = PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE;
                PendingIntent pi = PendingIntent.getActivity(activity, 1, open, flags);

                String text = body == null ? "" : body;
                Notification.Builder builder = new Notification.Builder(activity, CHANNEL_ID)
                        .setSmallIcon(android.R.drawable.ic_dialog_info)
                        .setContentTitle(title == null ? "行程罗盘" : title)
                        .setContentText(text)
                        .setStyle(new Notification.BigTextStyle().bigText(text))
                        .setColor(Color.parseColor("#185FA5"))
                        .setAutoCancel(true)
                        .setContentIntent(pi);
                nm.notify((int) (System.currentTimeMillis() % 100000), builder.build());
            } catch (Exception ignored) {
                // 通知失败不能影响网页主流程
            }
        });
        return true;
    }

    /**
     * 写入系统日历。与现有 ics 导出并存：ics 给别的日历用，这里是真正的跨应用回写。
     * 没有权限时先申请并告知网页重试，不静默失败。
     */
    @JavascriptInterface
    public boolean addCalendar(String title, String location, long startMs, long endMs, String desc) {
        if (activity.checkSelfPermission(Manifest.permission.WRITE_CALENDAR)
                != PackageManager.PERMISSION_GRANTED) {
            activity.requestPermissions(
                    new String[]{Manifest.permission.READ_CALENDAR,
                            Manifest.permission.WRITE_CALENDAR}, 102);
            toast("需要日历权限，请允许后再点一次");
            return false;
        }
        try {
            long calendarId = firstWritableCalendar();
            if (calendarId < 0) {
                toast("手机上没有可用的日历账户");
                return false;
            }
            long start = startMs > 0 ? startMs : System.currentTimeMillis();
            long end = endMs > start ? endMs : start + 30L * 60L * 1000L;

            ContentValues ev = new ContentValues();
            ev.put(CalendarContract.Events.CALENDAR_ID, calendarId);
            ev.put(CalendarContract.Events.TITLE, title == null ? "行程罗盘提醒" : title);
            ev.put(CalendarContract.Events.EVENT_LOCATION, location == null ? "" : location);
            ev.put(CalendarContract.Events.DESCRIPTION, desc == null ? "" : desc);
            ev.put(CalendarContract.Events.DTSTART, start);
            ev.put(CalendarContract.Events.DTEND, end);
            ev.put(CalendarContract.Events.EVENT_TIMEZONE, TimeZone.getDefault().getID());
            Uri uri = activity.getContentResolver().insert(CalendarContract.Events.CONTENT_URI, ev);
            if (uri == null) {
                toast("日历写入失败");
                return false;
            }

            long eventId = Long.parseLong(uri.getLastPathSegment());
            ContentValues rem = new ContentValues();
            rem.put(CalendarContract.Reminders.EVENT_ID, eventId);
            rem.put(CalendarContract.Reminders.MINUTES, 5);
            rem.put(CalendarContract.Reminders.METHOD, CalendarContract.Reminders.METHOD_ALERT);
            activity.getContentResolver().insert(CalendarContract.Reminders.CONTENT_URI, rem);
            toast("已加入系统日历，提前 5 分钟提醒");
            return true;
        } catch (Exception e) {
            toast("日历写入失败：" + e.getMessage());
            return false;
        }
    }

    private long firstWritableCalendar() {
        Cursor cursor = null;
        try {
            cursor = activity.getContentResolver().query(
                    CalendarContract.Calendars.CONTENT_URI,
                    new String[]{CalendarContract.Calendars._ID},
                    null, null, CalendarContract.Calendars._ID + " ASC LIMIT 1");
            if (cursor != null && cursor.moveToFirst()) {
                return cursor.getLong(0);
            }
        } finally {
            if (cursor != null) cursor.close();
        }
        return -1;
    }

    /** 系统分享：把当日播报直接发给同行人，不再依赖复制粘贴。 */
    @JavascriptInterface
    public void share(String text) {
        activity.runOnUiThread(() -> {
            try {
                Intent send = new Intent(Intent.ACTION_SEND);
                send.setType("text/plain");
                send.putExtra(Intent.EXTRA_TEXT, text == null ? "" : text);
                send.putExtra(Intent.EXTRA_SUBJECT, "行程罗盘 · 当日播报");
                activity.startActivity(Intent.createChooser(send, "分享给同行人"));
            } catch (Exception ignored) {
                toast("这台设备没有可用的分享应用");
            }
        });
    }

    @JavascriptInterface
    public void openSettings() {
        activity.runOnUiThread(((MainActivity) activity)::showServerDialog);
    }
}
