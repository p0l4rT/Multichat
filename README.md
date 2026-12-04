# Multichat

Chat de Twitch, YouTube, Kick y TikTok en una sola ventana, con panel de apoyos (bits, subs, Super Chats, Kicks y regalos de TikTok).

## Descargar

| [⬇ Windows](https://github.com/p0l4rT/Multichat/releases/latest/download/Multichat-Windows.zip) | [⬇ macOS](https://github.com/p0l4rT/Multichat/releases/latest/download/Multichat-macOS.zip) | [⬇ Linux](https://github.com/p0l4rT/Multichat/releases/latest/download/Multichat-Linux.tar.gz) |
|:---:|:---:|:---:|

Siempre bajan la versión más reciente. Las anteriores están en [Releases](https://github.com/p0l4rT/Multichat/releases).

## Usarlo

1. Descarga la versión de tu sistema (arriba).
2. Descomprímela y ábrela con doble clic.
   - **Windows:** si aparece "Windows protegió tu PC", elige *Más información → Ejecutar de todas formas*.
   - **macOS:** la primera vez dirá que no se puede abrir. Ve a *Ajustes del Sistema → Privacidad y seguridad*,
     baja hasta el aviso de Multichat y toca *Abrir de todos modos*. Solo se hace una vez.
   - **Linux:** descomprime y abre `Multichat`.
3. En la configuración escribe tus usuarios. Puedes usar solo una plataforma.

En OBS agrega una **Fuente de navegador** con `http://127.0.0.1:21213` mientras Multichat esté abierto.

## Sorteo multiplataforma

Con el botón del boleto abres un sorteo: tu público escribe la palabra (por ejemplo `!sorteo`) en Twitch, YouTube, Kick o TikTok.
Al girar la ruleta se elige al azar, con boletos extra opcionales para quien te apoyó. La ruleta también se ve en OBS,
y después ves lo que escribe el ganador en el chat.

## Crear las versiones

Las crea GitHub solo: sube este proyecto a un repositorio y crea una etiqueta, por ejemplo `v1.0.0`
(en GitHub: *Releases → Draft a new release → Choose a tag → v1.0.0 → Publish*).
En unos minutos aparecen `Multichat-Windows.zip`, `Multichat-macOS.zip` y `Multichat-Linux.tar.gz` en esa release.
