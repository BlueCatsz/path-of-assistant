// Presses keys and clicks in the test desktop. It refuses to run in any other one.
//
//   key <code ...>   press these keys together and let them go (codes of linux/input-event-codes.h)
//   move <x> <y>     click   down   up   scroll <distance>   wait <milliseconds>

#include <KWayland/Client/connection_thread.h>
#include <KWayland/Client/fakeinput.h>
#include <KWayland/Client/registry.h>
#include <QGuiApplication>
#include <QThread>
#include <QTimer>
#include <algorithm>
#include <cstdio>

using namespace KWayland::Client;

static void play(FakeInput *input, ConnectionThread *connection, const QStringList &words)
{
    const auto sent = [connection](int pause) {
        connection->flush();
        QThread::msleep(pause);
    };
    for (qsizetype i = 0; i < words.size();) {
        const QString action = words[i++];
        const auto number = [&] { return words.value(i++).toDouble(); };
        if (action == "key") {
            QList<int> keys;
            while (i < words.size() && words[i][0].isDigit())
                keys << words[i++].toInt();
            for (int key : keys) {
                input->requestKeyboardKeyPress(key);
                sent(20);
            }
            std::reverse(keys.begin(), keys.end());
            for (int key : keys) {
                input->requestKeyboardKeyRelease(key);
                sent(20);
            }
        } else if (action == "move") {
            const double x = number(), y = number();
            input->requestPointerMoveAbsolute(QPointF(x, y));
            sent(60);
        } else if (action == "scroll") {
            input->requestPointerAxis(Qt::Vertical, number());
            sent(60);
        } else if (action == "wait") {
            QThread::msleep(number());
        } else if (action == "down" || action == "up" || action == "click") {
            if (action != "up") {
                input->requestPointerButtonPress(Qt::LeftButton);
                sent(50);
            }
            if (action != "down") {
                input->requestPointerButtonRelease(Qt::LeftButton);
                sent(60);
            }
        } else {
            fprintf(stderr, "unknown action: %s\n", qPrintable(action));
            exit(2);
        }
    }
}

int main(int argc, char **argv)
{
    if (!qgetenv("WAYLAND_DISPLAY").startsWith("wl-poa-")) {
        fprintf(stderr, "refused: this is not the test desktop\n");
        return 2;
    }
    QGuiApplication app(argc, argv);
    auto *connection = ConnectionThread::fromApplication(&app);
    Registry registry;
    FakeInput *input = nullptr;
    registry.create(connection);
    QObject::connect(&registry, &Registry::fakeInputAnnounced, &app, [&](quint32 name, quint32 version) {
        input = registry.createFakeInput(name, version, &app);
    });
    QObject::connect(&registry, &Registry::interfacesAnnounced, &app, [&] {
        if (!input) {
            fprintf(stderr, "the desktop takes no made-up input\n");
            exit(1);
        }
        input->authenticate("path-of-assistant", "overlay check");
        connection->roundtrip();
        play(input, connection, app.arguments().mid(1));
        connection->roundtrip();
        QTimer::singleShot(100, &app, &QCoreApplication::quit);
    });
    registry.setup();
    return app.exec();
}
