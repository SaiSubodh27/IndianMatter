FROM continuumio/miniconda3:latest

WORKDIR /app

COPY environment.yaml .
RUN conda env create -f environment.yaml && conda clean -afy

SHELL ["conda", "run", "-n", "indianmatter-inference", "/bin/bash", "-c"]

COPY additional-softwares.sh .
RUN chmod +x additional-softwares.sh && ./additional-softwares.sh

COPY . .

ENV PYTHONUNBUFFERED=1 \
    PORT=5000 \
    INDIANMATTER_CHECKPOINTS_DIR=/app/src/checkpoints

EXPOSE 5000

CMD ["conda", "run", "--no-capture-output", "-n", "indianmatter-inference", \
     "gunicorn", "api:app", "-b", "0.0.0.0:5000", "--workers=1", "--threads=5", "--access-logfile", "-"]
