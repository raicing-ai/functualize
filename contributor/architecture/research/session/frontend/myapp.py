from functualize.app import FunctualizeApp, JobSources

app = FunctualizeApp(name="myapp", job_sources=JobSources(directories=["jobs"]))

if __name__ == "__main__":
    app.run()
