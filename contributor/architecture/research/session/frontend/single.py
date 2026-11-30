from functualize.app import FunctualizeApp


def hello() -> str:
    return "hi"


app = FunctualizeApp(name="single", jobs=[hello])

if __name__ == "__main__":
    app.run()
