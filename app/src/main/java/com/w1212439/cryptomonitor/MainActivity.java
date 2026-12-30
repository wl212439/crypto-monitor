package com.w1212439.cryptomonitor;

import android.app.Activity;
import android.content.Intent;
import android.os.Build;
import android.os.Bundle;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;

public class MainActivity extends Activity {
    private EditText proxyInput;
    private TextView statusText;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        if (Build.VERSION.SDK_INT >= 33) {
            requestPermissions(new String[]{"android.permission.POST_NOTIFICATIONS"}, 1);
        }

        LinearLayout layout = new LinearLayout(this);
        layout.setOrientation(LinearLayout.VERTICAL);
        layout.setPadding(32, 48, 32, 32);

        TextView title = new TextView(this);
        title.setText("多所低换手异动 + 链上钱包监控");
        title.setTextSize(20);
        layout.addView(title);

        proxyInput = new EditText(this);
        proxyInput.setHint("代理(可留空)，如 http://127.0.0.1:7890");
        layout.addView(proxyInput);

        Button startBtn = new Button(this);
        startBtn.setText("开始监控");
        startBtn.setOnClickListener(v -> startMonitor());
        layout.addView(startBtn);

        Button stopBtn = new Button(this);
        stopBtn.setText("停止监控");
        stopBtn.setOnClickListener(v -> stopService(new Intent(this, MonitorService.class)));
        layout.addView(stopBtn);

        statusText = new TextView(this);
        statusText.setText("状态：未启动\n强信号会以系统通知提醒。");
        statusText.setPadding(0, 24, 0, 0);
        layout.addView(statusText);

        setContentView(layout);
    }

    private void startMonitor() {
        String proxy = proxyInput.getText().toString().trim();
        Intent intent = new Intent(this, MonitorService.class);
        intent.putExtra("proxy", proxy);
        if (Build.VERSION.SDK_INT >= 26) {
            startForegroundService(intent);
        } else {
            startService(intent);
        }
        statusText.setText("状态：已启动后台监控\n日志目录: " + getFilesDir().getAbsolutePath());
    }
}
