package com.w1212439.cryptomonitor;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.Service;
import android.content.Intent;
import android.os.Build;
import android.os.IBinder;
import com.chaquo.python.PyObject;
import com.chaquo.python.Python;
import org.json.JSONObject;

public class MonitorService extends Service {
    private Thread worker;

    @Override
    public void onCreate() {
        super.onCreate();
        createChannel();
        startForeground(1, buildNotification("监控运行中", "正在轮询交易所与链上钱包..."));
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        String proxy = intent != null ? intent.getStringExtra("proxy") : "";
        if (proxy == null) proxy = "";

        if (worker == null || !worker.isAlive()) {
            final String proxyArg = proxy;
            worker = new Thread(() -> {
                try {
                    PyObject mod = Python.getInstance().getModule("monitor_core");
                    mod.callAttr("start_loop", this, getFilesDir().getAbsolutePath(), proxyArg);
                } catch (Exception e) {
                    notifySignal("服务异常", e.toString());
                }
            });
            worker.start();
        }
        return START_STICKY;
    }

    // 被 Python monitor_core 调用
    public void onSignal(String jsonStr) {
        try {
            JSONObject obj = new JSONObject(jsonStr);
            String type = obj.optString("type");
            if ("onchain".equals(type)) {
                notifySignal("链上异动",
                        obj.optString("wallet_label") + " " +
                        obj.optString("amount") + " " + obj.optString("symbol") +
                        " ≈$" + obj.optString("usd_est"));
            } else {
                notifySignal("合约/盘口异动",
                        obj.optString("base") + " (" + obj.optString("exchange") + ") " +
                        "换手=" + obj.optString("turnover_ratio") +
                        " OBI=" + obj.optString("obi"));
            }
        } catch (Exception ignored) {}
    }

    private void notifySignal(String title, String content) {
        NotificationManager nm = (NotificationManager) getSystemService(NOTIFICATION_SERVICE);
        Notification n = buildNotification(title, content);
        nm.notify((int) (System.currentTimeMillis() % 100000) + 2, n);
    }

    private void createChannel() {
        if (Build.VERSION.SDK_INT >= 26) {
            NotificationChannel ch = new NotificationChannel(
                    "monitor_ch", "监控通知", NotificationManager.IMPORTANCE_HIGH);
            NotificationManager nm = (NotificationManager) getSystemService(NOTIFICATION_SERVICE);
            nm.createNotificationChannel(ch);
        }
    }

    private Notification buildNotification(String title, String text) {
        Notification.Builder b;
        if (Build.VERSION.SDK_INT >= 26) {
            b = new Notification.Builder(this, "monitor_ch");
        } else {
            b = new Notification.Builder(this);
        }
        return b.setContentTitle(title)
                .setContentText(text)
                .setSmallIcon(android.R.drawable.stat_notify_sync)
                .setOngoing(true)
                .build();
    }

    @Override
    public void onDestroy() {
        try {
            Python.getInstance().getModule("monitor_core").callAttr("request_stop");
        } catch (Exception ignored) {}
        if (worker != null) worker.interrupt();
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }
}
