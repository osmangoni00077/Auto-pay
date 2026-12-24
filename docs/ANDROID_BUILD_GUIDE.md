# Android SMS Reader App — GitHub Actions Build Guide

## Automated Build via GitHub Actions (Recommended)
1. Push this repository to GitHub (`main` or `master` branch).
2. GitHub Actions automatically triggers `.github/workflows/build-apk.yml` whenever files in `android_app/` change, or manually via **Actions -> Build Android SMS Reader APK -> Run workflow**.
3. Once the workflow finishes, open the workflow run and download the **`payverify-sms-reader-debug`** artifact (`app-debug.apk`).

## Building a Signed Release APK on GitHub
1. Generate a keystore locally (`keytool -genkey -v -keystore release.jks ...`).
2. Base64-encode the `.jks` file and store `KEYSTORE_BASE64`, `KEYSTORE_PASSWORD`, `KEY_ALIAS`, and `KEY_PASSWORD` in **GitHub Repository Settings -> Secrets and variables -> Actions**.
3. Update `build-apk.yml` to decode the keystore and run `gradle assembleRelease`.

## Local Android Studio Build
Open the `android_app/` folder in Android Studio (JDK 17, Android SDK 35) and click **Build -> Build Bundle(s) / APK(s) -> Build APK(s)**.
