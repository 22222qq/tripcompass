package com.tripcompass.companion;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.view.Menu;
import android.view.MenuItem;
import android.view.View;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.EditText;
import android.widget.ProgressBar;
import android.widget.Toast;

/** WebView 外壳：承载现有 Web 应用，并暴露 TCBridge 原生能力。 */
public class MainActivity extends Activity {

    /**
     * 默认加载固定入口页，而不是直接写隧道域名。
     * 隧道地址变了只要改入口页里的 TARGET，APK 不用重新打包。
     * 入口页 1.6 秒后自动跳到当前隧道；入口页也支持手动填最新地址。
     */
    public static final String PAGES_ENTRY = "https://22222qq.github.io/tripcompass/";

    private WebView web;
    private ProgressBar progress;
    /** 冷启动时虚拟手机的网络可能比 Activity 晚就绪，主框架加载失败时自动重试。 */
    private int loadRetries = 0;
    private static final int MAX_RETRIES = 3;
    /** 自动弹出服务器设置框只触发一次，避免错误页反复打断。 */
    private boolean serverDialogShown = false;

    @SuppressLint("SetJavaScriptEnabled")
    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_main);
        web = findViewById(R.id.webview);
        progress = findViewById(R.id.progress);

        WebSettings settings = web.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setDatabaseEnabled(true);
        settings.setLoadWithOverviewMode(false);
        settings.setUseWideViewPort(true);
        settings.setBuiltInZoomControls(true);
        settings.setDisplayZoomControls(false);
        settings.setAllowFileAccess(false);
        settings.setCacheMode(WebSettings.LOAD_DEFAULT);
        settings.setUserAgentString(settings.getUserAgentString() + " TripCompassAndroid/1.0");

        web.addJavascriptInterface(new TcBridge(this), "TCBridge");
        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public void onProgressChanged(WebView view, int newProgress) {
                progress.setProgress(newProgress);
                progress.setVisibility(newProgress >= 100 ? View.GONE : View.VISIBLE);
            }
        });
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                String url = request.getUrl().toString();
                if (url.startsWith(serverUrl()) || url.startsWith("file:///android_asset/")) {
                    return false;
                }
                try {
                    startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url)));
                } catch (Exception ignored) {
                    // 无法处理的链接直接忽略，不白屏
                }
                return true;
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                progress.setVisibility(View.GONE);
                // 页面成功打开，下次再连不上可以重新引导。
                serverDialogShown = false;
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request,
                                        WebResourceError error) {
                // 只处理整页加载失败；图片等子资源失败不触发重载。
                if (!request.isForMainFrame()) return;
                if (loadRetries >= MAX_RETRIES) {
                    // 重试仍失败，说明服务器地址很可能变了，直接引导用户改地址。
                    if (!serverDialogShown) {
                        serverDialogShown = true;
                        Toast.makeText(MainActivity.this, R.string.connect_failed_hint,
                                Toast.LENGTH_LONG).show();
                        showServerDialog();
                    }
                    return;
                }
                loadRetries++;
                view.postDelayed(() -> view.loadUrl(serverUrl()), 2000L);
            }
        });

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU
                && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)
                != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, 101);
        }
        web.loadUrl(serverUrl());
    }

    private String serverUrl() {
        return getSharedPreferences("tc_settings", Context.MODE_PRIVATE)
                .getString("server_url", PAGES_ENTRY);
    }

    @Override
    public boolean onCreateOptionsMenu(Menu menu) {
        menu.add(Menu.NONE, 1, 0, R.string.menu_server);
        menu.add(Menu.NONE, 2, 1, R.string.menu_reload);
        return true;
    }

    @Override
    public boolean onOptionsItemSelected(MenuItem item) {
        if (item.getItemId() == 1) {
            showServerDialog();
            return true;
        }
        if (item.getItemId() == 2) {
            loadRetries = 0;
            web.loadUrl(serverUrl());
            return true;
        }
        return super.onOptionsItemSelected(item);
    }

    /** 服务器地址可改：真机同 WiFi 用电脑 IP，模拟器用 10.0.2.2。 */
    void showServerDialog() {
        EditText input = new EditText(this);
        input.setHint(R.string.server_hint);
        input.setText(serverUrl());
        input.setSingleLine(true);
        new AlertDialog.Builder(this)
                .setTitle(R.string.menu_server)
                .setView(input)
                .setNegativeButton(android.R.string.cancel, null)
                .setPositiveButton(android.R.string.ok, (dialog, which) -> {
                    String value = input.getText().toString().trim();
                    if (!value.startsWith("http://") && !value.startsWith("https://")) {
                        value = "http://" + value;
                    }
                    getSharedPreferences("tc_settings", Context.MODE_PRIVATE)
                            .edit().putString("server_url", value).apply();
                    Toast.makeText(this, R.string.server_saved, Toast.LENGTH_SHORT).show();
                    loadRetries = 0;
                    web.loadUrl(value);
                })
                .show();
    }

    @Override
    public void onBackPressed() {
        if (web.canGoBack()) {
            web.goBack();
        } else {
            super.onBackPressed();
        }
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == 101 && grantResults.length > 0
                && grantResults[0] == PackageManager.PERMISSION_GRANTED) {
            Toast.makeText(this, "通知已开启", Toast.LENGTH_SHORT).show();
        }
    }
}
