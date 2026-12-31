FROM nvcr.io/nvidia/tritonserver:26.05-py3
ARG MODEL
COPY --chown=1000:1000 ${MODEL}/config.pbtxt /models/${MODEL}/config.pbtxt
COPY --chown=1000:1000 ${MODEL}/1/model.pt /models/${MODEL}/1/model.pt
USER 1000:1000
ENTRYPOINT ["tritonserver","--model-repository=/models","--strict-readiness=true","--allow-grpc=false"]
