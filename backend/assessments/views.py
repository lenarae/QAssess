from django.http import JsonResponse

def health(request):
    return JsonResponse({"service": "QAssess API", "status": "ok"})
